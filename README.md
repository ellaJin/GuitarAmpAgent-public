# GuitarAmpAgent

An AI assistant for guitar multi-effects processors. Point it at a device, ask a
question, and get an answer grounded in that device's actual manual instead of general
guitar knowledge.

**Live demo: [guitareagent.com](https://guitareagent.com)**

Sign up with any email, enter the verification code, pick a device, and start asking.
Three devices are loaded: Mooer GE150 Pro, Boss GT-1, and Line 6 HX Effects.

> **This is a demo, not a product.** It runs on my own API credits, so each account is
> limited to 10 questions per day. Manual uploads are disabled in the deployed version.

![Login](frontend/assets/login.png)

---

## The problem

Multi-effects processors ship with hundreds of amp models, cabs, and effect blocks,
documented across several PDFs that are hard to search and harder to turn into "what do I
actually switch on to sound like this song."

General-purpose chat models answer these questions fluently and often wrongly. Ask one
for an AC/DC tone on a Mooer GE150 and it suggests a JTM45. That is a real Marshall amp
and a reasonable choice for the sound, but not something that exists on that pedal. The
answer reads as authoritative and is useless in front of the actual device.

---

## What it does

**Answers questions from the device's own manual.** One device can have several manuals.
The Boss GT-1 ships an owner's manual, a parameter guide, and an editor manual, and the
effect tables only exist in one of them. Retrieval covers all of them.

**Builds tone recipes for songs.** Which modules to switch on, which model to pick for
each, and rough parameter ranges, split into a rhythm and a lead setting.

![Tone recipe](frontend/assets/answer1.png)

**Manages multiple devices.** Bind several, switch the active one, and the knowledge base
and module allow-lists switch with it.

![Devices](frontend/assets/devices.png)

**Saves setups** to a song library, with the device they were built for.

---

## How it works

### Ingestion happens at upload time

All the expensive work is done once, when a manual is added through the admin page, not
per question. The PDF gets chunked and embedded, then a second model pass reads it and
pulls out structured rows: one per effect module, plus MIDI mappings where the device
supports them. Those rows are what later constrains the chat model's answers.

The upload form also carries a few device capability flags. The MIDI one gates whether
the MIDI extraction pass runs at all, so a device with no MIDI port doesn't burn model
calls looking for CC tables that don't exist.

Admin routes are enabled locally and excluded from the deployed build.

### Models

`qwen3.8-flash` through Alibaba DashScope's OpenAI-compatible endpoint handles chat, tone
recipes, and extraction. Qwen embeddings handle document and query vectors.

One config decides the model, so the app, the router, and every eval run on the same one.
Settings are per task:

| Task | Temperature | Notes |
|---|---|---|
| Manual Q&A | 0.2 | Facts should be stable from run to run |
| Tone recipes | 0.7 | Thinking turned off, 4096 max tokens |
| Router fallback | 0.0 | Short answer, one category name |

Tone recipes have thinking off for a measured reason. With it on, the model spent the whole
token budget on hidden reasoning and returned an empty answer, which then triggered a retry.
Turning it off for that one task took recipes from about 75 s to 9 to 19 s. Manual Q&A keeps
it on.

### Chunking

Chunk size is picked per document, not fixed globally. A parameter guide is dense tables
where small chunks keep related rows together. A Line 6 manual groups effects into long
category sections where cutting too finely separates a model name from its description.

| Profile | Size | Used for |
|---|---|---|
| `BOSS_FINE` | 450 tokens | Boss parameter guides, dense tables |
| `HELIX_COARSE` | larger | Line 6 manuals, long grouped sections |
| `DEFAULT_MED` | 800 tokens | Everything else |

Selection is by document type first, brand as fallback, then a safe default.

Every chunk starts with the section heading it belongs to, e.g. `[Section: Looper]`.
Headings are found by font size (or bold all-caps lines, which is how Boss marks them),
with filters for table-of-contents lines, full sentences, and numbered steps. Without
this, the second half of a long section lost its heading and stopped matching searches
for it.

Boss manuals draw button icons with a symbol font, so plain text extraction turned
"press [▼] and [▲]" into "press [I] and [H]". Each icon was rendered and checked by eye,
then mapped back, only inside that font.

`python -m app.scripts.reingest_chunks --rebuild` rebuilds every manual's chunks. It embeds
first and swaps old for new in one transaction, so a failure halfway never leaves a manual
with no chunks. Embeddings are sent 8 at a time, which measured 3.2x faster than one by one
with the same vectors.

### Extraction strategies

Each brand gets a strategy class deciding which pages are worth sending to the model,
what the prompt says, and how to normalize what comes back.

| Strategy | Effects | MIDI |
|---|---|---|
| Mooer GE | Tables of model name plus "based on" description | Not supported |
| Boss GT | Preamp and effect lists across multiple manuals | Not supported |
| Line 6 HX | Category-grouped blocks, chunk-ref linking | Supported |
| Generic | Fallback for unrecognized brands | Not supported |

Brand routing uses the upload form hint first, then the device name, then the manual text
itself. The fallbacks matter: a typo in the brand field would otherwise drop a device to
the generic strategy and quietly degrade every answer about it.

### Query routing

Questions are routed before the main model is called. Keyword rules run first, which
keeps the common cases free and deterministic. English keywords match whole words only,
so "again" no longer matches "gain" and "stone" no longer matches "tone". Only when no rule
matches does a small LLM call (temperature 0) pick the route. The route is decided once per
question and passed down, not recomputed.

| Route | Goes to |
|---|---|
| `INVENTORY` | Direct database query, no model call |
| `TONE_RECIPE` | Structured recipe against the device's module allow-lists |
| `MANUAL_QA` / `OTHER` | Retrieval-augmented agent over the manual |

Tone recipes require two independent signals: a song reference and a tone or setup
intent. An earlier version let a single word like "settings" trigger the route alone,
which turned "what is a preset?" into a tone recipe with the question itself in the song
field.

Song references include Chinese cues such as 想彈 and 這首, so "我想彈加州旅館" still gets a
recipe.

On a 58-question router set, rules alone are 77.6% and rules plus the LLM fallback are
100% (tuned on that set). On 12 questions written afterwards, the hybrid router got 11.

### Retrieval

Chunks live in Postgres with pgvector, searched by cosine distance and scoped to all
public knowledge sources belonging to the active device.

Scoping is by **device**, not by document. Scoping by document was the original design and
it broke quietly on any device with more than one manual, since the active source was
whichever one the user last activated rather than the one holding the answer.

A few things that matter in practice:

- The ivfflat index searches 100 lists, not the default 1. With 1 list, the search filtered
  by device after picking candidates, and could return zero rows for a device whose manual
  was in the database.
- Results farther than a cosine distance of 0.6 are not passed to the model. Useful hits
  were around 0.15 to 0.45; questions about things the manual doesn't cover scored 0.56
  and up.
- Each chunk is labeled with its manual and page, and answers end with the source.
- A user's own uploads are searched alongside the public sources, and nobody else's.

Tone recipes deliberately **do not** put the song name in the retrieval query. The manual
has nothing to say about any particular song. The query is built from the device name and
a fixed hint about amps, cabs, and effect blocks, so retrieval returns device constraints
and the song only shapes generation.

---

## Streaming

`/chat/stream` sends the answer as it is written, one JSON event per line: `start`, then
`status` and `token` events, then `done` or `error`. Manual and general answers appear word
by word. While the user waits, `status` events show what is happening (Thinking, Searching
the manual, Writing the answer). These come from real agent steps, not a timer.

Tone recipes and inventory answers are sent whole, because a recipe has to pass the JSON
parse and allow-list check before it can be shown. The older `/chat/query` endpoint still
returns the full answer in one response.

---

## Keeping the model inside the device's reality

The hard problem was not retrieval quality. It was that the model already knows a great
deal about guitar amps and will use that knowledge instead of the manual.

Manual chunks alone don't fix this. Whether the right module list lands in the retrieved
text is partly luck, and even when it does, nothing forces the model to use it.

Two layers:

**Retrieval side.** Module names for a category are queried directly from the extracted
rows, scoped by device, and passed into the prompt as an explicit allow-list. Structured
data, not text matched out of a snippet, so the list is complete and exact.

**Enforcement side.** After the JSON response is parsed, a deterministic pass walks the
signal chain and nulls out any module name not on the allow-list. It also drops a chain
line entirely when the device has no modules in that category, which is why an
effects-only unit like the HX Effects doesn't render an empty amp slot it never had.

The second layer exists because the first only asks. Prompt instructions are followed
most of the time, and the gap between "most of the time" and "always" is visible to
anyone trying the demo.

One thing this surfaced: `raw_type` is not a fixed enum. It is whatever the model wrote
while reading a given brand's manual, so delay is `DLY` on Boss and `DELAY` on the other
two, and every real noise gate ended up filed under `DYNAMICS` next to the compressors.
Category lookups pass a set of known spellings, and the gate list gets a second filter on
the module name so it stops handing back a compressor.

---

## Evaluation

A RAGAS-based endpoint replays questions through the full chat pipeline, collects
retrieved contexts, and scores answers with a judge model. Admin-only, disabled in the
demo.

Two scripts cover the fixed-set side:

| Script | What it checks |
|---|---|
| `app.llm.eval.eval_answers` | 24 questions with reference answers and pages, asked with and without retrieval, graded by a judge model. Two are about things the manuals don't contain, where "not in the manual" is the right answer. |
| `app.llm.eval.eval_llm` | The router on 58 questions plus 12 held out. Exits with an error if rules alone drop below 70%, so it can gate CI. |

Answer accuracy across runs: **92 to 100% with retrieval**, 17 to 33% without (where 58 to
75% of answers were made up). Failed answers are saved and checked by hand: most misses
have been judge mistakes, e.g. an answer marked wrong for adding a correct spec of the
battery model.

---

## Usage limits

**Per account, per day:** 10 chat queries plus a token ceiling. Both counters live on the
user row and reset lazily on the first request of a new day rather than through a
scheduled job. The date check, reset, limit check, and increment happen in one atomic
`UPDATE`, so concurrent requests cannot slip past the cap. A query that fails before
producing an answer refunds its slot.

**Signup:** rate limited per IP, on top of a per-address resend cooldown. Without the IP
limit, switching email addresses bypasses the cooldown and every send costs mail quota.

Admin routes are excluded from the deployed build entirely rather than left up behind a
token, since a token check that fails open is worse than no admin surface at all.

**Guest mode:** "Continue as guest" creates a temporary account with no password, a demo
device, and a 24-hour token. Guests get 10 messages, and their chats are not saved. The
guest counter is kept in memory, so it resets when the backend restarts.

---

## Accounts

Besides email signup and Google OAuth, users can reset a forgotten password. The page
gives the same answer whether or not the email exists, so it can't be used to find out who
has an account. The link is a signed token that lasts 30 minutes and carries a fingerprint
of the current password hash, so it stops working once the password changes.

Pages that need a login go through a protected route, and a 401 from the backend clears the
token and returns to the login page. The backend still does the real check.

---

## Stack

React and TypeScript on the front. FastAPI with a LangGraph tool-calling agent on the
back. PostgreSQL 16 with pgvector. JWT auth with Google OAuth and email verification
through Resend, or any SMTP server (e.g. Gmail) when no Resend key is set. Docker Compose locally, Railway and Cloudflare for the demo.

---

## Running locally

```bash
docker compose up -d db          # database only, backend runs on the host

cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

cd frontend
npm install
npm run dev
```

App comes up at `http://localhost:5173`, with admin routes enabled so you can add
devices.

On an existing database, apply the SQL files in `backend/sql/` once (usage limits and
signup tables). After pulling chunking changes, rebuild the manual chunks:

```bash
docker compose exec backend python -u -m app.scripts.reingest_chunks --rebuild
```

Email is optional locally. Set `RESEND_API_KEY`, or `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
and `SMTP_PASSWORD` in `backend/.env`. With neither, verification codes and reset links
are printed in the backend log. Two `.env` files are needed: one at the repo root for Docker Compose, one under
`backend/` for the application. See `frontend/.env.example` for the frontend variable.

---

## Known gaps

- Router keywords still miss some phrasings; the LLM fallback catches most of them
- Only amp and cab names get the deterministic post-parse check. Delay, reverb, and gate
  are constrained by prompt only
- Cross-brand `raw_type` normalization was designed but not built, so category lookups
  carry per-brand synonym sets instead
- The answer set is 24 questions, so scores move a few points between runs
- Eval scripts exist, but there are no unit tests and no CI yet
- Some false section headings remain in the Boss parameter guide (worst case: an odd label)

---

## License

Portfolio project. All rights reserved.
