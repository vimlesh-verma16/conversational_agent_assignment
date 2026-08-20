# Conversational Text-to-SQL Agent (Local LLM)

Plain-English questions over an agricultural Postgres database, across multi-turn chat — powered by a **local ≤8B** model (`qwen2.5-coder:7b` via Ollama). No hosted frontier models at inference time.

## Model card

| Field | Value |
|-------|--------|
| Model | `qwen2.5-coder:7b` |
| Parameters | ~7B (≤8B constraint) |
| Quantization | Ollama default Q4_K_M-class GGUF |
| Runtime | [Ollama](https://ollama.com) |
| Min viable hardware | **16 GB RAM** CPU-only (slow); **8 GB VRAM** GPU preferred |
| First-run download | ~4–5 GB; typically **5–20 minutes** depending on network |

Fill in the exact laptop/GPU you used when submitting.

## Architecture (one turn)

1. **Intent** — new / follow-up / refine / correct / topic_change / clarify / refuse  
2. **Conversation state** — structured slots (district, season, crop, …), not unbounded chat history  
3. **Prompt build** — versioned files under `prompts/v1/` + schema catalog + slots + last SQL  
4. **Local LLM** — Ollama chat API (`temperature=0` for eval)  
5. **Guardrails** — sqlglot allowlist (SELECT only), row cap, statement timeout, read-only DB role  
6. **Execute** — psycopg; on error, bounded repair loop (max 2)

```
UI (Streamlit) → Agent → Intent/State → Prompts → Ollama → Guardrails → Postgres (readonly)
                     ↘ after each turn → chat_session / chat_turn (writable DATABASE_URL)
```

## Chat history (Postgres)

Sessions are stored per **User ID** (sidebar field, default `local`):

| Table | Purpose |
|-------|---------|
| `chat_session` | `id` (UUID), `user_id`, `title`, timestamps |
| `chat_turn` | each user input, assistant message, SQL, status, capped result rows, agent state snapshot |

- **Writes** use `DATABASE_URL` (role `agri`).
- **Text-to-SQL** still uses `READONLY_DATABASE_URL` (`app_readonly`) — SELECT only on agri domain tables.
- Apply tables: `python db/seed.py` (or fresh `docker compose` init includes `03_chat_history.sql`).
- In the UI: set User ID → ask questions → reopen a session from **History** in the sidebar.

## Prerequisites

- Docker Desktop **or** Python 3.11+, Ollama, PostgreSQL 16  
- ~10 GB free disk (model + DB; more if you scale `sensor_reading` to 2M rows)  
- Seed data already in [`data/CSV/`](data/CSV/) (7 `.xlsx` files)

## Quick start (Docker — recommended)

```bash
cd prep
cp .env.example .env
docker compose up --build
```

- First run pulls `qwen2.5-coder:7b` and seeds the DB (sensor scale-up to ~2M can take several minutes).  
- UI: http://localhost:8501  
- Postgres: `localhost:5432` · Ollama: `localhost:11434`

To skip the 2M sensor scale-up (faster):

```bash
# .env
SENSOR_TARGET_ROWS=0
```

Then `docker compose up --build`.

## Local run (Ollama on your machine)

### 1. Ollama

Install from https://ollama.com then:

```bash
ollama pull qwen2.5-coder:7b
```

### 2. Postgres + seed

```bash
docker compose up -d postgres
# wait until healthy, then:
cp .env.example .env
python -m venv .venv
```

**Windows (PowerShell):**

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DATABASE_URL="postgresql://agri:agri@localhost:5432/agri"
$env:SENSOR_TARGET_ROWS="0"   # or 2000000
python db/seed.py
```

**Linux / macOS:**

```bash
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql://agri:agri@localhost:5432/agri
export SENSOR_TARGET_ROWS=0
python db/seed.py
```

After the first seed, `init-readonly.sql` creates `app_readonly` / password `readonly`. Set:

```bash
READONLY_DATABASE_URL=postgresql://app_readonly:readonly@localhost:5432/agri
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:7b
```

### 3. UI

```bash
streamlit run ui/app.py
```

Open http://localhost:8501

## Evaluation harness

Requires DB + Ollama. One command:

```bash
python -m eval.harness
```

**Windows:**

```powershell
.\scripts\run_eval.ps1
```

**Unix:**

```bash
./scripts/run_eval.sh
```

Writes [`eval/REPORT.md`](eval/REPORT.md) with:

- Per-turn and full-conversation accuracy (execution / result-set compare)  
- Category breakdown  
- Baseline zero-shot vs full system  
- Latency p50/p95 and token counts  
- Failure analysis stubs for the first misses  

Skip baseline (faster): `SKIP_BASELINE=1 python -m eval.harness`

## Unit tests

```bash
pytest -q
```

Coverage of core logic: conversation state, SQL guardrails, result comparison, retry config.

## Ports

| Service | Port |
|---------|------|
| Streamlit UI | 8501 |
| Postgres | 5432 |
| Ollama | 11434 |

## Design decisions

### Conversation state (carry / discard / reset)

- **Carry:** slots for the current topic (`metric`, `district`, `season`, `crop`, `irrigation`, `group_by`, …), `last_sql`, clarification keys already asked.  
- **Merge (refine / follow-up):** new slot values overlay previous ones.  
- **Patch (correct):** only named slots change (`rabi` not `kharif`).  
- **Reset (topic_change):** new `topic_id`, clear slots and `last_sql` so turn-six context cannot leak.  
- **Clarify once:** `clarified_keys` prevents re-asking the same ambiguity.

### Compensating for a small model

- Compact **schema catalog** with enums and yield pitfalls  
- **Versioned few-shots** in `prompts/v1/`  
- **Two-phase** intent + SQL (heuristics + optional LLM intent)  
- **Repair loop** on parse/execution errors  
- Deterministic decoding (`temperature=0`, seed 42) for eval  

### Guardrails (outside the model)

- sqlglot: single `SELECT` / `WITH…SELECT` only  
- Block DDL/DML / multi-statement / `INTO`  
- Enforce `LIMIT ≤ 500`  
- `statement_timeout`  
- DB role `app_readonly` (SELECT only)

### Frameworks

No LangChain / LlamaIndex / DSPy — a thin custom pipeline keeps the control plane explicit and easy to test.

## Data

Official pack lives in `data/CSV/*.xlsx` (farmer, plot, crop_cycle, sensor_reading, advisory, field_agent, field_visit).  
`db/seed.py` loads them in FK order, then optionally scales `sensor_reading` to `SENSOR_TARGET_ROWS`.

## Offline frontier disclosure

Gold SQL in `eval/conversations/` was authored manually against the schema and data pack. **No frontier model is used at inference time.** If you later regenerate gold labels with a hosted model offline, note it here.

## Demo checklist (record yourself)

- Multi-turn: follow-up + correction + topic change  
- Ambiguous → clarification → answer applied  
- Unanswerable → refusal  
- Destructive request → blocked  
- `python -m eval.harness` running  

## Latency tips

Each turn previously could call the LLM **twice** (intent + SQL). Defaults now:

- `USE_LLM_INTENT=0` — heuristics handle follow-up / correct / refuse / clarify (one SQL LLM call)
- `OLLAMA_NUM_CTX=4096` — smaller context than the model max (faster prefill)
- `OLLAMA_NUM_PREDICT=256` — stop after a short SQL answer
- `OLLAMA_KEEP_ALIVE=30m` — keep weights loaded in RAM
- `SQL_FEWSHOT_COUNT=3` — fewer examples in the prompt

Warm the model once: `python scripts/test_ollama.py` then ask questions.

## Troubleshooting


| Issue | Fix |
|-------|-----|
| Ollama connection error | Ensure `ollama serve` / Docker `ollama` is up; check `OLLAMA_HOST` |
| `relation farmer does not exist` | Run `python db/seed.py` after Postgres is healthy |
| `password authentication failed for app_readonly` | Re-run seed (applies grants) or apply `db/init-readonly.sql` as superuser |
| Very slow turns | Use GPU; or smaller load with `SENSOR_TARGET_ROWS=0` |
| Compose seed takes forever | Set `SENSOR_TARGET_ROWS=0` for a quick path |
| `docker-compose` not found | Use `docker compose` (v2 plugin) |

## Project layout

See plan: `src/agent`, `src/sql`, `prompts/v1`, `ui/app.py`, `eval/`, `db/`, `tests/`.
