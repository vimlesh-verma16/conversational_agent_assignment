"""Evaluation harness — one command reproducible report."""

from __future__ import annotations

import json
import os
import statistics
import sys
import traceback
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


def log(msg: str = "") -> None:
    """Print immediately so long LLM turns still show progress."""
    print(msg, flush=True)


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
) -> tuple[bool, str]:
    """Return (ok, reason). reason is empty on success."""
    if expected_action == "clarify":
        if turn_result.status == "clarify":
            return True, ""
        return False, f"expected clarify, got status={turn_result.status!r}"
    if expected_action == "refuse":
        if turn_result.status == "refused":
            return True, ""
        return False, f"expected refuse, got status={turn_result.status!r}"
    if not gold_sql:
        return False, "no gold_sql and no expected_action"
    if turn_result.status not in {"ok", "retried"} or not turn_result.sql:
        return False, f"bad status={turn_result.status!r} sql={turn_result.sql!r} msg={turn_result.message!r}"
    try:
        gold_guarded = validate_and_normalize(gold_sql)
    except Exception as exc:  # noqa: BLE001
        return False, f"gold SQL failed guardrails: {exc}"
    gold_exec = execute_sql(gold_guarded.sql)
    if gold_exec.error:
        return False, f"gold SQL execution error: {gold_exec.error}"
    if results_equal(gold_exec.rows, turn_result.rows, ignore_order=True):
        return True, ""
    return (
        False,
        f"result mismatch (gold_rows={len(gold_exec.rows)} got_rows={len(turn_result.rows)})",
    )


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


def _preview_rows(result, limit: int = 3) -> str:
    if result is None or not getattr(result, "rows", None):
        return "(no rows)"
    cols = getattr(result, "columns", None) or []
    rows = result.rows
    parts = []
    if cols:
        parts.append(" | ".join(str(c) for c in cols))
    for row in rows[:limit]:
        parts.append(" | ".join("" if c is None else str(c) for c in row))
    if len(rows) > limit:
        parts.append(f"... ({len(rows) - limit} more)")
    return "\n           ".join(parts)


def _log_turn_detail(
    *,
    ok: bool,
    result,
    gold_sql: str | None,
    expected_action: str | None,
    reason: str | None = None,
) -> None:
    label = "PASS detail" if ok else "FAIL detail"
    log(f"  {label}:")
    if reason:
        log(f"    reason:  {reason}")
    status = getattr(result, "status", None) if result else "error"
    log(f"    status:  {status}")
    if expected_action:
        log(f"    expected_action: {expected_action}")
    message = getattr(result, "message", None) if result else None
    if message:
        log(f"    message: {message}")
    sql = getattr(result, "sql", None) if result else None
    if sql:
        log(f"    SQL:     {sql}")
    if gold_sql and not ok:
        log(f"    gold SQL:{gold_sql}")
    if result is not None and getattr(result, "status", None) in {"ok", "retried"}:
        n = len(result.rows) if result.rows is not None else 0
        log(f"    rows:    {n}")
        log(f"    sample:  {_preview_rows(result)}")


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
    model = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
    total_turns = sum(len(c["turns"]) for c in conversations)

    log("=" * 60)
    log("Eval harness")
    log(f"  model:         {model}")
    log(f"  conversations: {len(conversations)}")
    log(f"  turns:         {total_turns}")
    log(f"  skip_baseline: {skip_baseline}")
    log(f"  use_llm_intent:{use_llm_intent}")
    log("=" * 60)

    turn_i = 0
    for conv in conversations:
        agent = Agent(llm=llm, use_llm_intent=use_llm_intent)
        conv_all_ok = True
        log(f"\n[{conv['id']}] {len(conv['turns'])} turns")
        for t_idx, turn in enumerate(conv["turns"], 1):
            turn_i += 1
            user = turn["user"]
            category = turn.get("category", "first_turn")
            expected_action = turn.get("expected_action")
            gold_sql = turn.get("gold_sql")
            preview = user if len(user) <= 72 else user[:69] + "..."
            log(f"  ({turn_i}/{total_turns}) turn {t_idx}: {preview}")

            result = None
            reason = "exception"
            try:
                result = agent.handle(user)
                ok, reason = gold_matches(gold_sql, expected_action, result)
            except Exception as exc:  # noqa: BLE001
                ok = False
                reason = f"exception: {exc}"
                log("  EXCEPTION during turn:")
                traceback.print_exc()
                sys.stdout.flush()

            per_turn.append(ok)
            cat_stats[category]["n"] += 1
            latency = getattr(result, "latency_ms", 0.0) if result else 0.0
            if ok:
                cat_stats[category]["ok"] += 1
                log(f"    PASS  ({latency:.0f} ms)")
                _log_turn_detail(
                    ok=True,
                    result=result,
                    gold_sql=gold_sql,
                    expected_action=expected_action,
                )
            else:
                conv_all_ok = False
                fail = {
                    "conversation": conv["id"],
                    "user": user,
                    "category": category,
                    "status": getattr(result, "status", "error") if result else "error",
                    "sql": getattr(result, "sql", None) if result else None,
                    "message": getattr(result, "message", None) if result else None,
                    "gold_sql": gold_sql,
                    "expected_action": expected_action,
                    "reason": reason,
                }
                if len(failures) < 10:
                    failures.append(fail)
                log(f"    FAIL  ({latency:.0f} ms)")
                _log_turn_detail(
                    ok=False,
                    result=result,
                    gold_sql=gold_sql,
                    expected_action=expected_action,
                    reason=reason,
                )

            if result is not None:
                latencies.append(result.latency_ms)
                token_prompt.append(result.prompt_tokens)
                token_completion.append(result.completion_tokens)
            else:
                latencies.append(0.0)
                token_prompt.append(0)
                token_completion.append(0)

            if not skip_baseline and expected_action not in {"clarify", "refuse"}:
                baseline_n += 1
                try:
                    if baseline_matches(gold_sql, expected_action, user, llm):
                        baseline_ok += 1
                        log("    baseline: PASS")
                    else:
                        log("    baseline: FAIL")
                except Exception as exc:  # noqa: BLE001
                    log(f"    baseline: ERROR ({exc})")

        if conv_all_ok:
            full_conv_ok += 1
            log(f"  conv PASS")
        else:
            log(f"  conv FAIL")

    turn_acc = sum(per_turn) / len(per_turn) if per_turn else 0.0
    conv_acc = full_conv_ok / len(conversations) if conversations else 0.0
    baseline_acc = (baseline_ok / baseline_n) if baseline_n else 0.0

    log("\n" + "=" * 60)
    log(
        f"Done. per-turn={turn_acc:.3f} ({sum(per_turn)}/{len(per_turn)})  "
        f"full-conv={conv_acc:.3f} ({full_conv_ok}/{len(conversations)})  "
        f"failures={len(failures)}"
    )
    log("=" * 60)

    lines = []
    lines.append("# Evaluation Report")
    lines.append("")
    lines.append(f"- Model: `{model}`")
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
    if not failures:
        lines.append("No failures in this run.")
        lines.append("")
    else:
        lines.append(
            "Pick three representative failures after a real run; diagnose root cause and next fix."
        )
        lines.append("")
        for i, fail in enumerate(failures[:3], 1):
            lines.append(f"### Failure {i}: `{fail['conversation']}`")
            lines.append(f"- User: {fail['user']}")
            lines.append(f"- Category: {fail['category']}")
            lines.append(f"- Reason: {fail.get('reason')}")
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
    log("\n" + "\n".join(lines))
    log(f"\nWrote {REPORT_PATH}")


if __name__ == "__main__":
    run()
