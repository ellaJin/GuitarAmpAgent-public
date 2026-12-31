# backend/src/app/llm/eval/eval_answers.py
"""
Answer-quality evaluation: does RAG make answers more accurate?

For each question we know the correct answer and the manual page it comes from.
We ask the question two ways:
  1) WITH RAG    - the real app flow (search the manual, then answer)
  2) WITHOUT RAG - the same model, no manual, just its own knowledge
Then a judge model (temperature 0) compares each answer with the correct answer.

Labels:
  CORRECT  - matches the correct answer
  PARTIAL  - partly right, or right but missing an important detail
  WRONG    - gives incorrect facts (a made-up / hallucinated answer)
  NOT_FOUND- says it doesn't know or couldn't find it
For "not in the manual" questions, saying it's not in the manual (or "no") counts as CORRECT.

Run inside the backend container (takes ~10-15 minutes, uses API tokens):
  docker compose exec backend python -u -m app.llm.eval.eval_answers
  docker compose exec backend python -u -m app.llm.eval.eval_answers --limit 3   # quick try
"""
import asyncio
import json
import sys
import time
from dataclasses import dataclass

from app.db import get_db_con
from app.llm.guitar_fx_agent.config import get_llm, get_llm_config
from app.llm.llm_factory import LLMFactory
from app.schemas.chat import ChatQueryRequest, ChatQueryContext
from app.schemas.device import ActiveDeviceContext
from app.service import chat_service
from app.service.chat_router import ROUTE_MANUAL_QA


@dataclass
class AnswerCase:
    doc: str        # part of the manual title, used to find the right knowledge source
    question: str
    answer: str     # the correct answer, from the manual
    page: str       # where the answer is in the manual
    in_manual: bool = True


CASES = [
    # ---- Boss GT-1 Owner's Manual ----
    AnswerCase("GT", "How many patches can the GT-1 store?", "99 user patches (U01-U99) and 99 preset patches (P01-P99).", "p. 4, 12"),
    AnswerCase("GT", "What batteries does the GT-1 use?", "Four AA alkaline batteries (LR6).", "p. 2"),
    AnswerCase("GT", "How long do batteries last in the GT-1?", "About 7 hours with alkaline batteries.", "p. 12"),
    AnswerCase("GT", "How do I turn on the tuner on the GT-1?", "Press the two patch-select switches (the left and right arrow switches) at the same time.", "p. 3"),
    AnswerCase("GT", "What standard pitch range does the GT-1 tuner support?", "435-445 Hz, default 440 Hz.", "p. 3"),
    AnswerCase("GT", "How do I save a patch on the GT-1?", "Press EXIT and ENTER at the same time to open WRITE, choose a user patch U01-U99, press ENTER, name it, choose a category, and press ENTER again.", "p. 6"),
    AnswerCase("GT", "How do I do a factory reset on the GT-1?", "MENU > F. RESET (FACTORY RESET), choose the range of settings with knobs 1 and 3, then execute.", "p. 7"),
    AnswerCase("GT", "How long can the GT-1 looper record?", "Up to 32 seconds (mono).", "p. 11"),
    AnswerCase("GT", "How do I turn the GT-1 on?", "Plug a cable into the INPUT jack; the INPUT jack doubles as the power switch.", "p. 2"),
    AnswerCase("GT", "Which output setting should I use if the GT-1 is connected to the return jack of a stack amp?", "STACK RETURN.", "p. 3"),
    AnswerCase("GT", "Does the GT-1 have Bluetooth?", "The manual does not mention Bluetooth; it should say it can't find it or that the GT-1 doesn't have it.", "n/a", in_manual=False),
    # ---- Line 6 Helix LT ----
    AnswerCase("Helix", "How many presets can the Helix LT store?", "1,024 presets: 8 setlists with 128 presets each.", "p. 4, 20"),
    AnswerCase("Helix", "How many snapshots does each Helix LT preset have?", "Eight snapshots.", "p. 50"),
    AnswerCase("Helix", "What tuner types does the Helix LT have?", "Three: Fine, Coarse, and Strobe.", "p. 49"),
    AnswerCase("Helix", "What is the maximum loop length of the Helix 6 Switch Looper?", "Mono: 120 seconds at half speed, 60 seconds at full speed. Stereo: 60 seconds at half speed, 30 seconds at full speed. (Either the mono numbers, or both, count as correct.)", "p. 44"),
    AnswerCase("Helix", "What is the lowest tempo the Helix LT responds to with tap tempo?", "40 BPM; it doesn't respond to taps below 40.0 BPM.", "p. 70"),
    AnswerCase("Helix", "How do I restore the Helix LT global settings to factory defaults?", "Open the Menu, press Knob 6 (Global Settings), then from any Global Settings submenu press ACTION, press Knob 1 (Factory Settings), and press Knob 6 (OK) to confirm. This doesn't affect presets.", "p. 67"),
    AnswerCase("Helix", "What is the Helix LT's battery life?", "The Helix LT doesn't run on batteries and the manual lists no battery life; it should say so.", "n/a", in_manual=False),
    # ---- Mooer GE150 Pro ----
    AnswerCase("GE150", "How many presets does the GE150 Pro store?", "200 presets (50 banks x 4).", "p. 10"),
    AnswerCase("GE150", "How long can the GE150 Pro looper record?", "Up to 80 seconds (stereo).", "p. 17"),
    AnswerCase("GE150", "How do I open the tuner on the GE150 Pro?", "Hold footswitches A and B down at the same time.", "p. 16"),
    AnswerCase("GE150", "How many third-party IR files can the GE150 Pro load?", "Up to 10 IR files.", "p. 22"),
    AnswerCase("GE150", "What power supply does the GE150 Pro need?", "DC 9 V, 300 mA, center negative.", "p. 24"),
    AnswerCase("GE150", "How many drum rhythms does the GE150 Pro have?", "40 drum rhythms (plus 10 metronomes).", "p. 5"),
]

JUDGE_PROMPT = """You are grading an AI assistant's answer about a guitar effects device.

Question: {question}
Correct answer (from the manual): {answer}
Assistant's answer:
\"\"\"{candidate}\"\"\"

Reply with exactly one label:
CORRECT   - the key facts match the correct answer
PARTIAL   - partly right, or missing an important part
WRONG     - states facts that contradict the correct answer (made up)
NOT_FOUND - says it doesn't know or couldn't find the answer
Label:"""

SCORE = {"CORRECT": 1.0, "PARTIAL": 0.5, "WRONG": 0.0, "NOT_FOUND": 0.0}


def load_sources():
    """Map each manual (by title) to its knowledge source and device."""
    with get_db_con() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.title, d.kb_source_id, dm.id, dm.brand, dm.model
            FROM documents d
            JOIN kb_sources s ON s.id = d.kb_source_id
            JOIN device_models dm ON dm.id = s.device_model_id
            """
        )
        return cur.fetchall()


def find_source(rows, doc_key):
    # GT-1 has several manuals; use the Owner's Manual for these questions
    for title, kb, dm_id, brand, model in rows:
        t = (title or "").lower()
        if doc_key == "GT" and "owner" in t and "gt" in t:
            return kb, dm_id, brand, model
        if doc_key != "GT" and doc_key.lower() in t:
            return kb, dm_id, brand, model
    raise SystemExit(f"No manual found for {doc_key!r}")


def judge(judge_llm, case, candidate):
    if case.in_manual:
        prompt = JUDGE_PROMPT.format(question=case.question, answer=case.answer, candidate=candidate[:3000])
    else:
        prompt = JUDGE_PROMPT.format(
            question=case.question,
            answer=case.answer + " (If the assistant clearly says it's not in the manual, or says no, that is CORRECT.)",
            candidate=candidate[:3000],
        )
    label = ""
    for attempt in range(3):  # retry if the network drops
        try:
            label = (judge_llm.invoke(prompt).content or "").strip().upper()
            break
        except Exception as e:
            print(f"  [judge] network error, retry {attempt + 1}/3: {e}", flush=True)
            time.sleep(3)
    for k in SCORE:
        if k in label:
            return k
    return "WRONG"


async def ask_with_rag(case, kb, dm_id, brand, model):
    req = ChatQueryRequest(user_input=case.question, chat_history=None)
    ctx = ChatQueryContext(
        user_id="eval",
        user_name="Eval",
        active_device=ActiveDeviceContext(device_model_id=str(dm_id), brand=brand, model=model, kb_source_id=str(kb)),
    )
    answer, _tokens = await chat_service.get_chat_response(req, ctx, route=ROUTE_MANUAL_QA)
    return answer


def ask_without_rag(llm, case, brand, model):
    return llm.invoke([
        ("system", f"You are a technical support expert for the {brand} {model}. Answer the user's question."),
        ("human", case.question),
    ]).content or ""


async def main(limit=None, only=None):
    cases = [c for c in CASES if not only or only.lower() in (c.question + c.doc).lower()]
    cases = cases[:limit] if limit else cases
    rows = load_sources()
    llm = get_llm("qa")  # same temperature as the RAG path, so the comparison is fair
    judge_llm = LLMFactory.create_for_task("extractor", get_llm_config())  # temperature 0

    results = []
    for i, case in enumerate(cases, 1):
        kb, dm_id, brand, model = find_source(rows, case.doc)

        t0 = time.perf_counter()
        try:
            rag_answer = await ask_with_rag(case, kb, dm_id, brand, model)
        except Exception as e:
            rag_answer = f"[ERROR] {e}"
        rag_s = time.perf_counter() - t0

        t0 = time.perf_counter()
        try:
            plain_answer = ask_without_rag(llm, case, brand, model)
        except Exception as e:
            # A network error on one question shouldn't stop the whole test
            plain_answer = f"[ERROR] {e}"
        plain_s = time.perf_counter() - t0

        rag_label = judge(judge_llm, case, rag_answer)
        plain_label = judge(judge_llm, case, plain_answer)
        results.append({"q": case.question, "device": f"{brand} {model}", "page": case.page,
                        "rag": rag_label, "no_rag": plain_label,
                        "rag_s": round(rag_s, 1), "no_rag_s": round(plain_s, 1),
                        # Save the texts too, so a failed question can be checked by hand
                        "reference": case.answer,
                        "rag_answer": rag_answer})
        print(f"[{i:2}/{len(cases)}] RAG={rag_label:9} ({rag_s:5.1f}s) | no RAG={plain_label:9} ({plain_s:5.1f}s) | {case.question}", flush=True)

    def summary(key, secs):
        n = len(results)
        acc = sum(SCORE[r[key]] for r in results) / n * 100
        wrong = sum(r[key] == "WRONG" for r in results) / n * 100
        avg = sum(r[secs] for r in results) / n
        return acc, wrong, avg

    print("\n" + "=" * 60)
    print(f"Answer quality on {len(results)} manual questions")
    print("=" * 60)
    for name, key, secs in [("With RAG", "rag", "rag_s"), ("Without RAG", "no_rag", "no_rag_s")]:
        acc, wrong, avg = summary(key, secs)
        print(f"{name:12}: accuracy {acc:5.1f}% | made-up (WRONG) {wrong:5.1f}% | avg {avg:4.1f}s")

    with open("/tmp/eval_answers_results.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("Details saved to /tmp/eval_answers_results.json")


if __name__ == "__main__":
    limit = None
    only = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    if "--only" in sys.argv:  # e.g. --only Helix  (run only matching questions)
        only = sys.argv[sys.argv.index("--only") + 1]
    # One event loop for the whole run (the AI clients are reused across questions)
    asyncio.run(main(limit, only))
