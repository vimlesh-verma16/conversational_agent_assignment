# Conversational Text-to-SQL Agent

Assignment deliverable: a **conversational** text-to-SQL system for an agricultural advisory Postgres database, running a **local open-weights model ≤8B** (no hosted frontier models at inference time).

Non-technical users ask vague questions, refine them, correct themselves, and change topics. The hard part is turn four of a session—not a single well-formed query.

---

## Model card

| Field | Value |
|-------|--------|
| **Name** | `qwen2.5-coder:7b` |
| **Parameter count** | ~7.6B (≤8B) |
| **Quantization** | Q4_K_M (Ollama GGUF) |
| **Runtime** | [Ollama](https://ollama.com) (Docker or host) |
| **Hardware used** | _(fill in before submission, e.g. Windows laptop, 16 GB RAM, CPU-only / RTX …)_ |
| **Minimum viable** | 16 GB RAM CPU-only (slow); **8 GB VRAM** GPU preferred |
| **First-run model download** | ~4.4 GB; typically **5–20 minutes** depending on network |

No GPT / Claude / Gemini (or similar) are called at inference time.

---

## What the sidebar “Conversation state” JSON is

The problem statement (Task 4 + Task 7) requires:

> *Some visibility into the conversation state the agent is actually using*  
> *The README must explain what you carry forward, what you discard, and how you decide*

That JSON **is** the agent’s working memory for the current topic. It is **not** a dump of the full chat transcript.

Example when idle (before any question)—everything empty is expected:

```json
{
  "topic_id": "1f0f49cc",
  "slots": { "district": null, "season": null, ... },
  "pending_clarification": null,
  "last_sql": null,
  "last_intent": null,
  "turn_count": 0,
  "clarified_keys": []
}
```

After  
“Average yield in Belgaum last kharif” → “What about Dharwad?”  
you should see slots like `district=Dharwad`, `season=kharif`, plus `last_sql`.

| Field | Purpose (maps to Task 4) |
|-------|---------------------------|
| `topic_id` | Current topic boundary. New id on topic change so old context cannot leak. |
| `slots` | Structured filters (district, season, crop, irrigation, metric, `group_by`, …). Used for **reference resolution**, **refinement**, and **correction**. |
| `pending_clarification` | Set when the agent asks a clarifying question; cleared when the user answers. |
| `clarified_keys` | Ambiguities already resolved—**do not ask the same thing again**. |
| `last_sql` | Previous SQL for the current topic (helps follow-ups). |
| `last_intent` | Last classified move: `follow_up`, `refine`, `correct`, `topic_change`, … |
| `turn_count` | Turns in this topic. |

**Carry forward:** current-topic slots, `last_sql`, `clarified_keys`.  
**Discard / reset:** on `topic_change` or New chat—new `topic_id`, clear slots and `last_sql` (bounded context).  
**Why slots instead of raw history:** a 7B model is weak at long chat; compact slots + schema catalog + few-shots beat dumping six turns of prose into the prompt.

Separately, **UI chat history** (and optional Postgres `chat_session` / `chat_turn`) stores what the user said and what SQL/results came back. That is display/audit persistence—not the same as this agent state JSON.

---

## Architecture — lifecycle of one turn

```
User message
    → Intent (new / follow_up / refine / correct / topic_change / clarify / refuse)
    → Update conversation state (slots)
    → Build prompt (prompts/v1 + schema catalog + slots + last_sql)
    → Local Ollama (qwen2.5-coder:7b)
    → Guardrails outside the model (sqlglot SELECT-only, LIMIT, timeout)
    → Execute on Postgres as app_readonly
    → On SQL error: bounded repair loop (max 2)
    → Return SQL + result table + status (ok / retried / refused / clarify)
    → (UI) Persist turn to chat_session / chat_turn if history DB is available
```

Code separation (assignment deliverable):

| Concern | Location |
|---------|----------|
| Prompt / context | `prompts/v1/*`, `src/agent/prompts.py`, `src/schema/catalog.py` |
| Model invocation | `src/agent/llm.py` |
| Conversation state | `src/agent/state.py`, `src/agent/intent.py` |
| SQL guardrails + execute | `src/sql/guardrails.py`, `src/sql/executor.py` |
| Orchestration | `src/agent/orchestrator.py` |
| UI | `ui/app.py` |
| Eval | `eval/harness.py`, `eval/conversations/` |

Prompts are **versioned files**, not inline f-string templates.

---

## Setup and run

### Prerequisites

- Docker Desktop **or** Python 3.11+, Ollama, PostgreSQL 16  
- ~10 GB free disk (model + DB)  
- Seed data in [`data/CSV/`](data/CSV/) (seven `.xlsx` tables)

### Quick start (Docker)

```bash
cp .env.example .env
docker compose up --build
```

- Pulls `qwen2.5-coder:7b` (~4.4 GB) and seeds Postgres  
- UI: http://localhost:8501 · Postgres `:5432` · Ollama `:11434`  
- Faster first run: set `SENSOR_TARGET_ROWS=0` in `.env` (skips scaling sensors toward ~2M)

### Local run (Ollama on host)

```bash
ollama pull qwen2.5-coder:7b
docker compose up -d postgres
python -m venv .venv
```

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DATABASE_URL="postgresql://agri:agri@localhost:5432/agri"
$env:SENSOR_TARGET_ROWS="0"
python db/seed.py
streamlit run ui/app.py
```

**Linux / macOS:**

```bash
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql://agri:agri@localhost:5432/agri
export SENSOR_TARGET_ROWS=0
python db/seed.py
streamlit run ui/app.py
```

Ensure `.env` has:

```bash
READONLY_DATABASE_URL=postgresql://app_readonly:readonly@localhost:5432/agri
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:7b
```

CLI smoke tests:

```bash
python scripts/test_ollama.py
python scripts/ask.py "How many farmers are in Belgaum?"
```

---

## Database

Seven domain tables (seeded from `data/CSV/*.xlsx`):  
`farmer`, `plot`, `crop_cycle`, `sensor_reading`, `advisory`, `field_agent`, `field_visit`.

`SENSOR_TARGET_ROWS` (default in compose often `2000000`) optionally scales `sensor_reading` after load—query shape matters at large row counts.

**Guardrail roles**

- `app_readonly` — SELECT only; used for generated SQL  
- `agri` (`DATABASE_URL`) — seed + optional chat history writes  

Optional history tables: `chat_session`, `chat_turn` (per User ID in the UI sidebar).

---

## Conversational behaviour (Task 4)

| User move | Agent behaviour |
|-----------|-----------------|
| Reference resolution (“What about Dharwad?”) | Replace `district` slot; keep season/metric; regenerate SQL |
| Refinement (“Only irrigated plots”) | Add irrigation filter; keep prior slots |
| Correction (“rabi, not kharif”) | Patch `season`; keep the rest |
| Topic change (“How many field agents?”) | New `topic_id`; clear slots |
| Ambiguous | Ask once; store answer; `clarified_keys` blocks re-asking |
| Unanswerable / destructive | **Refuse** (no hallucinated columns); destructive SQL blocked outside the model |

---

## Guardrails (Task 5) — outside the model

A prompt saying “only write SELECT” is not enough. This system enforces:

1. Read-only DB role (`app_readonly`)  
2. sqlglot parse / allowlist — single `SELECT` / `WITH…SELECT` only  
3. Row cap (`LIMIT ≤ 500`)  
4. Statement timeout  
5. Bounded repair loop on invalid/failing SQL (max 2)  
6. Refusal for out-of-schema questions  

---

## Interface (Task 7)

Streamlit UI (`ui/app.py`):

- Conversation history with **SQL visible** each turn  
- Result table  
- Status badges: ok / retried / refused / clarify / error  
- Sidebar: **live conversation state JSON** (required visibility)  
- Loading, empty, and error states  
- Session history list (Postgres-backed) by User ID  

---

## Evaluation harness (Task 6)

```bash
python -m eval.harness
# or: .\scripts\run_eval.ps1  /  ./scripts/run_eval.sh
```

- **16** labelled conversations under [`eval/conversations/`](eval/conversations/) (3–5 turns, gold SQL or `clarify`/`refuse` actions)  
- **Execution accuracy** — compare result sets (order/alias insensitive), not SQL strings  
- **Live terminal logs** — per-turn PASS/FAIL with reason, got vs gold SQL, and traceback on exceptions (flushed so progress shows during long LLM calls)  
- Reports: per-turn accuracy, full-conversation accuracy, category breakdown, **baseline zero-shot vs full system**, latency p50/p95, tokens/turn, failure analysis  
- Output: [`eval/REPORT.md`](eval/REPORT.md)  

Determinism aids: `LLM_TEMPERATURE=0`, Ollama `seed=42`, fixed prompt version `v1`.

Skip baseline for a faster run: `SKIP_BASELINE=1 python -m eval.harness`

---

## Unit tests

```bash
pytest -q
# optional: pytest --cov=src --cov=eval.compare -q
```

Covers conversation state merge/reset/correction, SQL guardrails, result-set comparison, retry config, history serialization helpers.

---

## Design decisions and trade-offs

### Context construction

Compact schema catalog (enums, yield pitfalls: prefer `actual_yield`, `plot.district`) + few-shot SQL examples (`SQL_FEWSHOT_COUNT=3`) + current slots + `last_sql`. Avoids stuffing raw multi-turn chat into a small context window.

### Conversation state

Structured slots (see JSON section above), not unbounded transcript. Topic reset on unrelated questions implements **bounded context**.

### Compensating for a 7B model

Schema digest, few-shots, heuristic intent (default `USE_LLM_INTENT=0` to avoid a second LLM round-trip), SQL repair loop, `temperature=0`.

### Guardrail strategy

Defense in depth: parse-time allowlist + DB role + LIMIT + timeout. Model is not trusted to self-police.

### Frameworks

No LangChain / LlamaIndex / DSPy—thin custom pipeline so intent, state, prompts, and guardrails stay explicit and unit-testable.

### What we would do with more time

- Stronger schema-grounded refusal (column/table mention checks)  
- Broader clarification coverage beyond yield/season  
- True window-function few-shots  
- Run and publish a full honest `eval/REPORT.md` on target hardware  
- GPU path documentation with measured p50/p95  

---

## Offline frontier disclosure

Gold SQL in `eval/conversations/` was authored against the schema and data pack. **No frontier model is used at inference time.** If gold labels are later regenerated with a hosted model offline, disclose that here.

---

## Demo video checklist (submission)

Record:

1. Multi-turn: follow-up + correction + topic change  
2. Ambiguous question → clarification → answer used  
3. Unanswerable → refusal  
4. Destructive query blocked  
5. Evaluation harness running  

---

## Latency tips (laptop / CPU)

- Default: one SQL LLM call per turn (`USE_LLM_INTENT=0`)  
- `OLLAMA_NUM_CTX=4096`, `OLLAMA_NUM_PREDICT=256`, `OLLAMA_KEEP_ALIVE=30m`  
- Warm once: `python scripts/test_ollama.py`  

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Ollama connection error | `ollama serve` / Docker `ollama` up; check `OLLAMA_HOST` |
| `relation farmer does not exist` | `python db/seed.py` after Postgres is healthy |
| `app_readonly` auth failed | Re-run seed or apply `db/init-readonly.sql` |
| Empty conversation state JSON | Normal before the first question; ask something and slots fill |
| Slow turns on CPU | Expected for 7B; use GPU or keep model warm |
| History unavailable | Seed creates `chat_session` / `chat_turn`; check `DATABASE_URL` |

---

## Project layout

```
prompts/v1/          versioned prompt artifacts
src/agent/           state, intent, LLM, orchestrator
src/sql/             guardrails, executor, repair
src/schema/          schema catalog for prompts
src/history/         chat_session / chat_turn persistence
ui/app.py            Streamlit UI
db/                  schema, seed, readonly role, chat history DDL
eval/                conversations + harness + REPORT.md
tests/               unit tests
scripts/             ask.py, test_ollama.py, run_eval.*
```
