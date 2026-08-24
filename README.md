# Conversational Text-to-SQL Agent

Local conversational text-to-SQL over an agricultural Postgres database, using an open-weights model ≤8B (no hosted frontier models at inference time).

---

## Repo setup

```bash
git clone <repo-url>
cd conversational_agent_assignment
```

See [Setup and run](#setup-and-run) below for environment setup and launch instructions.

---

## Model card


| Field                        | Value                                                                             |     |
| ---------------------------- | --------------------------------------------------------------------------------- | --- |
| **Name**                     | `qwen2.5-coder:7b`                                                                |     |
| **Parameter count**          | ~7.6B (≤8B)                                                                       |     |
| **Quantization**             | Q4_K_M (Ollama GGUF)                                                              |     |
| **Runtime**                  | [Ollama](https://ollama.com) (Docker or host)                                     |     |
| **Hardware used**            | Windows 11 laptop, Intel Core i5-10210U, 16 GB RAM, CPU-only (Intel UHD Graphics) |     |
| **Minimum viable**           | 16 GB RAM CPU-only (slow); **8 GB VRAM** GPU preferred                            |     |
| **First-run model download** | ~4.4 GB; typically **5–20 minutes** depending on network                          |     |


No GPT / Claude / Gemini (or similar) are called at inference time.

---



## Setup and run

**Hardware:** 16 GB RAM recommended (CPU-only works; GPU with ≥8 GB VRAM is faster). ~10 GB free disk for model + database.

### Docker (recommended)

**1. Create the environment file**

```bash
cp .env.example .env
```

**2. Build and start the stack**

```bash
docker compose up --build
```

Compose pulls `qwen2.5-coder:7b` (~4.4 GB) into Ollama and seeds the Postgres database. The first run takes longer while the model downloads.

**3. Open the app**

| Service  | Address                                        |
| -------- | ---------------------------------------------- |
| UI       | [http://localhost:8501](http://localhost:8501) |
| Postgres | `localhost:5432`                               |
| Ollama   | `localhost:11434`                              |

### Evaluation harness (Task 6)

```bash
python -m eval.harness
```

Generates the evaluation report at [eval/REPORT.md](eval/REPORT.md).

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
```


| Concern                  | Location                                                        |
| ------------------------ | --------------------------------------------------------------- |
| Prompt / context         | `prompts/v1/*`, `src/agent/prompts.py`, `src/schema/catalog.py` |
| Model invocation         | `src/agent/llm.py`                                              |
| Conversation state       | `src/agent/state.py`, `src/agent/intent.py`                     |
| SQL guardrails + execute | `src/sql/guardrails.py`, `src/sql/executor.py`                  |
| Orchestration            | `src/agent/orchestrator.py`                                     |


Prompts are versioned files under `prompts/v1/`, not inline f-string templates.

---



## Design decisions and trade-offs



### Context construction

Compact schema catalog (enums, yield pitfalls such as prefer `actual_yield` and `plot.district`) + few-shot SQL examples (`SQL_FEWSHOT_COUNT=3`) + current slots + `last_sql`. Avoids stuffing raw multi-turn chat into a small context window.

### Conversation state — carry forward, discard, decide

State is structured slots for the **current topic**, not the full chat transcript.


| Carry forward                                                     | Discard / reset                                                           |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Slots (district, season, crop, irrigation, metric, `group_by`, …) | On `topic_change` or New chat: new `topic_id`, clear slots and `last_sql` |
| `last_sql`, `clarified_keys`                                      | Six-turns-ago filters never leak into an unrelated question               |


**How we decide:** heuristic intent classifies each turn (`follow_up` / `refine` / `correct` keep or patch slots; `topic_change` resets). Clarifications set `pending_clarification`; answers go into slots and `clarified_keys` so the same ambiguity is not asked again.

### Compensating for a 7B model

Schema digest, few-shots, heuristic intent (default `USE_LLM_INTENT=0` — one LLM call per turn), bounded SQL repair loop, `temperature=0`.

### Guardrail strategy

Enforced **outside** the model: read-only DB role (`app_readonly`), sqlglot SELECT/CTE allowlist, `LIMIT ≤ 500`, statement timeout, bounded repair (max 2), schema-grounded refusal. The model is not trusted to self-police.