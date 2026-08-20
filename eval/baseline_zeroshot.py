"""Zero-shot baseline: same model, no state / few-shot / repair."""

from __future__ import annotations

import time
from dataclasses import dataclass

from src.agent.llm import LLMClient
from src.schema.catalog import get_schema_digest
from src.sql.executor import execute_sql
from src.sql.guardrails import GuardrailError, validate_and_normalize


@dataclass
class BaselineResult:
    sql: str | None
    columns: list
    rows: list
    status: str
    latency_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: str | None = None


def run_zeroshot(question: str, llm: LLMClient | None = None) -> BaselineResult:
    llm = llm or LLMClient()
    t0 = time.perf_counter()
    system = "You write PostgreSQL SELECT queries. Return SQL only."
    user = (
        f"Schema:\n{get_schema_digest()}\n\n"
        f"Question: {question}\n\nSQL:"
    )
    try:
        resp = llm.complete_detailed(system=system, user=user, temperature=0.0)
        text = resp.text
    except Exception as exc:  # noqa: BLE001
        return BaselineResult(
            sql=None,
            columns=[],
            rows=[],
            status="error",
            latency_ms=(time.perf_counter() - t0) * 1000,
            error=str(exc),
        )
    try:
        guarded = validate_and_normalize(text)
        sql = guarded.sql
    except GuardrailError as exc:
        return BaselineResult(
            sql=text,
            columns=[],
            rows=[],
            status="error",
            latency_ms=(time.perf_counter() - t0) * 1000,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
            error=str(exc),
        )
    result = execute_sql(sql)
    latency = (time.perf_counter() - t0) * 1000
    if result.error:
        return BaselineResult(
            sql=sql,
            columns=[],
            rows=[],
            status="error",
            latency_ms=latency,
            prompt_tokens=resp.prompt_tokens,
            completion_tokens=resp.completion_tokens,
            error=result.error,
        )
    return BaselineResult(
        sql=sql,
        columns=result.columns,
        rows=result.rows,
        status="ok",
        latency_ms=latency,
        prompt_tokens=resp.prompt_tokens,
        completion_tokens=resp.completion_tokens,
    )
