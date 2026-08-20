"""Evaluation harness — one command reproducible report."""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from eval.baseline_zeroshot import run_zeroshot
from eval.compare import results_equal
from src.agent.llm import LLMClient
from src.agent.orchestrator import Agent
from src.sql.executor import execute_sql
from src.sql.guardrails import validate_and_normalize


CONV_DIR = Path(__file__).parent / "conversations"
REPORT_PATH = Path(__file__).parent / "REPORT.md"


def load_conversations() -> list[dict]:
    files = sorted(CONV_DIR.glob("conv_*.json"))
    out = []
    for f in files:
        out.append(json.loads(f.read_text(encoding="utf-8")))
    return out


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    vals = sorted(values)
    k = (len(vals) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(vals) - 1)
    if f == c:
        return vals[f]
    return vals[f] + (vals[c] - vals[f]) * (k - f)


def gold_matches(
    gold_sql: str | None,
    expected_action: str | None,
    turn_result,
) -> bool:
    if expected_action == "clarify":
        return turn_result.status == "clarify"
    if expected_action == "refuse":
        return turn_result.status == "refused"
    if not gold_sql:
        return False
    if turn_result.status not in {"ok", "retried"} or not turn_result.sql:
        return False
    gold_exec = execute_sql(validate_and_normalize(gold_sql).sql)
    if gold_exec.error:
        return False
    return results_equal(gold_exec.rows, turn_result.rows, ignore_order=True)


def baseline_matches(gold_sql: str | None, expected_action: str | None, question: str, llm: LLMClient) -> bool:
    if expected_action in {"clarify", "refuse"}:
        # baseline has no clarify/refuse engineering — count as miss unless we detect refuse heuristically
        return False
    if not gold_sql:
        return False
    b = run_zeroshot(question, llm=llm)
    if b.status != "ok":
        return False
    gold_exec = execute_sql(validate_and_normalize(gold_sql).sql)
    if gold_exec.error:
        return False
    return results_equal(gold_exec.rows, b.rows, ignore_order=True)


def run() -> None:
    llm = LLMClient()
    conversations = load_conversations()
    if not conversations:
        raise SystemExit(f"No conversations in {CONV_DIR}")

    per_turn = []
    cat_stats = defaultdict(lambda: {"ok": 0, "n": 0})
    latencies = []
    token_prompt = []
    token_completion = []
    full_conv_ok = 0
    baseline_ok = 0
    baseline_n = 0
    failures = []

    skip_baseline = os.environ.get("SKIP_BASELINE", "0") == "1"
    use_llm_intent = os.environ.get("USE_LLM_INTENT", "0") == "1"

    for conv in conversations:
        agent = Agent(llm=llm, use_llm_intent=use_llm_intent)
        conv_all_ok = True
        for turn in conv["turns"]:
            user = turn["user"]
            category = turn.get("category", "first_turn")
            expected_action = turn.get("expected_action")
            gold_sql = turn.get("gold_sql")

            result = agent.handle(user)
            ok = gold_matches(gold_sql, expected_action, result)
            per_turn.append(ok)
            cat_stats[category]["n"] += 1
            if ok:
                cat_stats[category]["ok"] += 1
            else:
                conv_all_ok = False
                if len(failures) < 10:
                    failures.append(
                        {
                            "conversation": conv["id"],
                            "user": user,
                            "category": category,
                            "status": result.status,
                            "sql": result.sql,
                            "message": result.message,
                            "gold_sql": gold_sql,
                            "expected_action": expected_action,
                        }
                    )

            latencies.append(result.latency_ms)
            token_prompt.append(result.prompt_tokens)
            token_completion.append(result.completion_tokens)

            if not skip_baseline and expected_action not in {"clarify", "refuse"}:
                baseline_n += 1
                if baseline_matches(gold_sql, expected_action, user, llm):
                    baseline_ok += 1

        if conv_all_ok:
            full_conv_ok += 1

    turn_acc = sum(per_turn) / len(per_turn) if per_turn else 0.0
    conv_acc = full_conv_ok / len(conversations) if conversations else 0.0
    baseline_acc = (baseline_ok / baseline_n) if baseline_n else 0.0

    lines = []
    lines.append("# Evaluation Report")
    lines.append("")
    lines.append(f"- Model: `{os.environ.get('OLLAMA_MODEL', 'qwen2.5-coder:7b')}`")
    lines.append(f"- Conversations: {len(conversations)}")
    lines.append(f"- Turns: {len(per_turn)}")
    lines.append("")
    lines.append("## Accuracy")
    lines.append("")
    lines.append(f"- **Per-turn accuracy:** {turn_acc:.3f} ({sum(per_turn)}/{len(per_turn)})")
    lines.append(
        f"- **Full-conversation accuracy:** {conv_acc:.3f} ({full_conv_ok}/{len(conversations)})"
    )
    lines.append(
        f"- **Baseline zero-shot per-turn (answerable turns):** {baseline_acc:.3f} ({baseline_ok}/{baseline_n})"
    )
    lines.append(
        f"- **Delta (system − baseline):** {turn_acc - baseline_acc:.3f}"
    )
    lines.append("")
    lines.append("## Category breakdown")
    lines.append("")
    lines.append("| Category | Accuracy | Correct | Total |")
    lines.append("|----------|----------|---------|-------|")
    for cat, st in sorted(cat_stats.items()):
        acc = st["ok"] / st["n"] if st["n"] else 0
        lines.append(f"| {cat} | {acc:.3f} | {st['ok']} | {st['n']} |")
    lines.append("")
    lines.append("## Latency & tokens")
    lines.append("")
    lines.append(f"- Latency p50: {percentile(latencies, 50):.0f} ms")
    lines.append(f"- Latency p95: {percentile(latencies, 95):.0f} ms")
    lines.append(
        f"- Prompt tokens / turn (mean): {statistics.mean(token_prompt) if token_prompt else 0:.1f}"
    )
    lines.append(
        f"- Completion tokens / turn (mean): {statistics.mean(token_completion) if token_completion else 0:.1f}"
    )
    lines.append("")
    lines.append("## Failure analysis")
    lines.append("")
    lines.append(
        "Pick three representative failures after a real run; diagnose root cause and next fix."
    )
    lines.append("")
    for i, fail in enumerate(failures[:3], 1):
        lines.append(f"### Failure {i}: `{fail['conversation']}`")
        lines.append(f"- User: {fail['user']}")
        lines.append(f"- Category: {fail['category']}")
        lines.append(f"- Status: {fail['status']}")
        lines.append(f"- Message: {fail['message']}")
        lines.append(f"- Generated SQL: `{fail['sql']}`")
        lines.append(f"- Gold SQL: `{fail['gold_sql']}`")
        lines.append(
            "- **Root cause (fill after inspection):** e.g. slot not carried / wrong column / join miss"
        )
        lines.append(
            "- **Fix idea:** e.g. stronger few-shot, stricter slot merge, catalog hint"
        )
        lines.append("")

    lines.append("## Notes")
    lines.append("")
    lines.append(
        "- Execution accuracy compares result sets (order/alias insensitive), not SQL strings."
    )
    lines.append(
        "- Baseline is the same local model with zero-shot prompting and no conversation state, few-shots, or repair loop."
    )
    lines.append(
        "- Gold SQL for the evaluation set was authored manually against the schema/data pack "
        "(disclose any frontier-model assistance used offline here if applicable)."
    )

    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nWrote {REPORT_PATH}")


if __name__ == "__main__":
    run()
