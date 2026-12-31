# backend/src/app/llm/eval/eval_llm.py
"""
LLM Pipeline Evaluation Script (面試展示 / CI 回歸測試用)
執行方式（在 backend/ 目錄下）：
  1) 純規則 + Mock 測試（不花 API Token，1 秒跑完）：
     python -m src.app.llm.eval.eval_llm
  2) 啟用真實 LLM 測試 Hybrid Router：
     在下面將 USE_REAL_LLM 改為 True（需先確認 backend/.env 已填好 API Key）
"""
import os
import sys
import time
from dataclasses import dataclass
from typing import List, Optional

from app.llm.llm_factory import LLMConfig
from app.service.chat_router import (
    ROUTE_INVENTORY,
    ROUTE_MANUAL_QA,
    ROUTE_OTHER,
    ROUTE_TONE_RECIPE,
    route_query,
)
from app.service.effects.llm_effect_extractor import LLMEffectExtractor

# 是否呼叫真實 LLM API（設為 False 時只跑 Rule-based + Mock Extractor）
# 也可以不改代碼，用環境變數開啟：USE_REAL_LLM=1
USE_REAL_LLM = os.getenv("USE_REAL_LLM", "0") == "1"

# Rule-only 準確度低於這個數字就回傳錯誤代碼，讓 CI（例如 GitHub Actions）擋下這次修改
MIN_RULE_ACCURACY = 70.0


@dataclass
class RouterCase:
    query: str
    expected: str
    note: str = ""


# 涵蓋「明確關鍵字」與「模糊口語」的 Golden Dataset
ROUTER_EVAL_DATASET: List[RouterCase] = [
    # ================= INVENTORY (12) =================
    RouterCase("我目前绑定了哪些设备？", ROUTE_INVENTORY, "明確關鍵字"),
    RouterCase("what devices are in my account?", ROUTE_INVENTORY, "明確關鍵字"),
    RouterCase("list my devices", ROUTE_INVENTORY, "明確關鍵字"),
    RouterCase("which device is currently active?", ROUTE_INVENTORY, "明確關鍵字"),
    RouterCase("我绑定的设备列表", ROUTE_INVENTORY, "明確關鍵字"),
    RouterCase("幫我列一下我擁有的器材", ROUTE_INVENTORY, "模糊口語（需 LLM Fallback）"),
    RouterCase("我的設備有哪些？", ROUTE_INVENTORY, "繁體中文"),
    RouterCase("目前啟用的是哪一台？", ROUTE_INVENTORY, "繁體中文"),
    RouterCase("我帳號裡有幾台效果器？", ROUTE_INVENTORY, "繁體中文"),
    RouterCase("我现在用的是哪个设备？", ROUTE_INVENTORY, "模糊口語（需 LLM Fallback）"),
    RouterCase("do I have the Helix connected to my account?", ROUTE_INVENTORY, "模糊口語（需 LLM Fallback）"),
    RouterCase("show me the gear I own", ROUTE_INVENTORY, "模糊口語（需 LLM Fallback）"),

    # ================= TONE_RECIPE (13) =================
    RouterCase("Hotel California by Eagles solo tone settings", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("这首歌的音色参数怎么调，失真多少？", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("How do I get the Sweet Child O' Mine tone?", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("give me preset settings for a blues sound", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("what delay and reverb settings for an ambient sound?", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("dial in a clean jazz tone", ROUTE_TONE_RECIPE, "明確關鍵字"),
    RouterCase("Hotel California 的音色參數", ROUTE_TONE_RECIPE, "中英混合"),
    RouterCase("這首歌的音色怎麼調？", ROUTE_TONE_RECIPE, "繁體中文"),
    RouterCase("失真要開多少才像金屬樂？", ROUTE_TONE_RECIPE, "繁體中文"),
    RouterCase("我想做出像 John Mayer 那種微破音的感覺", ROUTE_TONE_RECIPE, "模糊口語（需 LLM Fallback）"),
    RouterCase("彈 Nirvana 前奏要怎麼配才像", ROUTE_TONE_RECIPE, "模糊口語（需 LLM Fallback）"),
    RouterCase("I want to sound like David Gilmour", ROUTE_TONE_RECIPE, "模糊口語（需 LLM Fallback）"),
    RouterCase("推荐一个适合摇滚的预设", ROUTE_TONE_RECIPE, "模糊口語（需 LLM Fallback）"),

    # ================= MANUAL_QA (14) =================
    RouterCase("怎么用 USB 连接电脑录音？", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("how to do a factory reset?", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("How do I update the firmware?", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("where is the FX loop on the Helix?", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("how to save a patch", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("how to connect to my computer for recording", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("怎么恢复出厂设置", ROUTE_MANUAL_QA, "明確關鍵字"),
    RouterCase("MIDI 要怎麼接", ROUTE_MANUAL_QA, "中英混合"),
    RouterCase("怎麼連接耳機？", ROUTE_MANUAL_QA, "繁體中文"),
    RouterCase("電池可以用多久？", ROUTE_MANUAL_QA, "繁體中文"),
    RouterCase("我的踏板突然沒聲音，怎麼重設？", ROUTE_MANUAL_QA, "模糊口語（需 LLM Fallback）"),
    RouterCase("the screen is frozen, what should I do?", ROUTE_MANUAL_QA, "模糊口語（需 LLM Fallback）"),
    RouterCase("how do I return to the default settings?", ROUTE_MANUAL_QA, "邊界：含 settings，易誤判為 TONE"),
    RouterCase("how many presets can the GT-1 store?", ROUTE_MANUAL_QA, "邊界：含 how many，易誤判為 INVENTORY"),

    # ================= OTHER (11) =================
    RouterCase("你好，今天過得怎麼樣？", ROUTE_OTHER, "閒聊"),
    RouterCase("推薦幾首適合初學者練習的歌", ROUTE_OTHER, "非設備/非參數問答"),
    RouterCase("hello", ROUTE_OTHER, "閒聊"),
    RouterCase("thanks!", ROUTE_OTHER, "閒聊"),
    RouterCase("你是誰？", ROUTE_OTHER, "閒聊"),
    RouterCase("tell me a joke", ROUTE_OTHER, "閒聊"),
    RouterCase("what's the weather today?", ROUTE_OTHER, "非設備問題"),
    RouterCase("推薦一把適合新手的吉他", ROUTE_OTHER, "非設備/非參數問答"),
    RouterCase("what's a good song to learn first?", ROUTE_OTHER, "邊界：含 song，但不是音色問題"),
    RouterCase("如何練習換和弦？", ROUTE_OTHER, "邊界：含「如何」，但不是設備問題"),
    RouterCase("吉他手每天要練多久？", ROUTE_OTHER, "非設備問題"),

    # ================= Trick cases added after code review (8) =================
    RouterCase("it doesn't work again", ROUTE_MANUAL_QA, "陷阱：again 含 gain、doesn't 含單引號"),
    RouterCase("can I request an equipment list?", ROUTE_INVENTORY, "陷阱：request/equipment 含 eq（需 LLM Fallback）"),
    RouterCase("what EQ settings for a funk tone?", ROUTE_TONE_RECIPE, "整字比對：EQ 要能對到"),
    RouterCase("how many devices do I have?", ROUTE_INVENTORY, "how many devices 才是設備問題"),
    RouterCase("how do I restore factory default?", ROUTE_MANUAL_QA, "重設問題"),
    RouterCase("我想彈加州旅館", ROUTE_TONE_RECIPE, "真實使用者問題（需 LLM Fallback）"),
    RouterCase("how do I save my preset?", ROUTE_MANUAL_QA, "陷阱：preset 含 reset"),
    RouterCase("what's the best stone for a necklace?", ROUTE_OTHER, "陷阱：stone 含 tone、what's 含單引號"),
]


# Held-out set: written AFTER the router was tuned, and never used to change keywords or prompts.
# Its accuracy shows how the router does on questions it has not "seen".
ROUTER_HOLDOUT_DATASET: List[RouterCase] = [
    RouterCase("which pedals are linked to my account?", ROUTE_INVENTORY, "held-out"),
    RouterCase("我現在綁了哪些效果器？", ROUTE_INVENTORY, "held-out"),
    RouterCase("list everything I own", ROUTE_INVENTORY, "held-out"),
    RouterCase("make me sound like Slash", ROUTE_TONE_RECIPE, "held-out"),
    RouterCase("我想要 U2 那種空間感的吉他", ROUTE_TONE_RECIPE, "held-out"),
    RouterCase("give me a shoegaze patch", ROUTE_TONE_RECIPE, "held-out"),
    RouterCase("how do I turn on the tuner?", ROUTE_MANUAL_QA, "held-out"),
    RouterCase("踏板沒有聲音怎麼辦？", ROUTE_MANUAL_QA, "held-out"),
    RouterCase("what's the max input voltage?", ROUTE_MANUAL_QA, "held-out"),
    RouterCase("what's a good warm-up exercise?", ROUTE_OTHER, "held-out"),
    RouterCase("誰是最偉大的吉他手？", ROUTE_OTHER, "held-out"),
    RouterCase("can you recommend a guitar teacher?", ROUTE_OTHER, "held-out"),
]


class _MockLLM:
    """用來測試 LLMEffectExtractor Self-Correction Retry 的模擬模型"""

    def __init__(self, responses: List[str]):
        self.responses = responses
        self.idx = 0

    def invoke(self, prompt: str):
        resp = self.responses[min(self.idx, len(self.responses) - 1)]
        self.idx += 1

        class _Msg:
            content = resp

        return _Msg()


def eval_router(llm_cfg: Optional[LLMConfig] = None, dataset: Optional[List[RouterCase]] = None, title: str = "Chat Router Evaluation") -> float:
    print("\n" + "=" * 55)
    print(f"1. {title}")
    print("=" * 55)

    mode = "Hybrid (Rule + LLM Fallback)" if llm_cfg else "Rule-Only Baseline"
    correct = 0
    total_ms = 0.0
    mismatches: List[str] = []

    cases = dataset if dataset is not None else ROUTER_EVAL_DATASET
    for case in cases:
        t0 = time.perf_counter()
        pred = route_query(case.query, llm_cfg=llm_cfg)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        total_ms += elapsed_ms

        is_ok = pred == case.expected
        if is_ok:
            correct += 1
        else:
            mismatches.append(
                f"  - [{case.note}] '{case.query}' | expected={case.expected}, got={pred}"
            )

    n = len(cases)
    acc = (correct / n) * 100 if n else 0.0
    avg_ms = total_ms / n if n else 0.0

    print(f"Mode          : {mode}")
    print(f"Total Cases   : {n}")
    print(f"Accuracy      : {correct}/{n} ({acc:.1f}%)")
    print(f"Avg Latency   : {avg_ms:.2f} ms")
    if mismatches:
        print("Mismatches    :")
        for line in mismatches:
            print(line)
    return acc


def eval_extractor_retry() -> None:
    print("\n" + "=" * 55)
    print("2. LLMEffectExtractor Self-Correction Evaluation (Mock)")
    print("=" * 55)

    # 模擬：第一次回傳損壞的 JSON，第二次修正成合法 JSON
    mock_llm = _MockLLM([
        '```json\n{"modules": [{"name": "Overdrive", "type": "DST",}\n```',  # 多了一個逗號
        '{"modules": [{"name": "Overdrive", "type": "DST"}]}',               # 合法 JSON
    ])
    extractor = LLMEffectExtractor(llm=mock_llm, device_name="Boss GT-1000", max_retries=1)
    dummy_prompt = "Extract effect modules from this guitar manual page. " * 3

    result = extractor.extract(dummy_prompt, output_key="modules")
    metrics = extractor.last_metrics

    print(f"Parse OK      : {metrics['ok']}")
    print(f"Retries Used  : {metrics['retries']}")
    print(f"Items Parsed  : {metrics['item_count']}")
    print(f"Latency       : {metrics['latency_ms']:.2f} ms")
    print(f"Output Sample : {result}")


def main() -> None:
    # 先跑 Rule-only Baseline
    rule_acc = eval_router(llm_cfg=None)

    # 如果啟用真實 LLM，再跑 Hybrid Router 對比
    if USE_REAL_LLM:
        # 用跟 App 一樣的模型設定，測出來的數字才代表真實情況
        from app.llm.guitar_fx_agent.config import get_llm_config
        llm_cfg = get_llm_config()
        eval_router(llm_cfg=llm_cfg)
        # Questions the router was never tuned on
        eval_router(llm_cfg=llm_cfg, dataset=ROUTER_HOLDOUT_DATASET, title="Held-out Router Evaluation (never used for tuning)")

    # 測試 Extractor 自我修正與指標紀錄
    eval_extractor_retry()
    print("\nEvaluation completed.\n")

    if rule_acc < MIN_RULE_ACCURACY:
        print(f"FAIL: rule-only accuracy {rule_acc:.1f}% is below {MIN_RULE_ACCURACY:.1f}%")
        sys.exit(1)


if __name__ == "__main__":
    main()