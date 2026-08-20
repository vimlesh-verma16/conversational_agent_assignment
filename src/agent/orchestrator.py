"""Agent orchestrator: intent → state → SQL → guardrails → execute → repair."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from src.agent.intent import IntentResult, classify_intent
from src.agent.llm import LLMClient
from src.agent.prompts import load_prompt
from src.agent.state import ConversationState, Slots
from src.schema.catalog import get_schema_digest
from src.sql.executor import QueryResult, execute_sql
from src.sql.guardrails import GuardrailError, is_destructive_attempt, validate_and_normalize
from src.sql.repair import build_repair_user_message


@dataclass
class TurnResult:
    status: str  # ok | retried | refused | clarify | error
    message: str
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    retries: int = 0
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    state_snapshot: dict[str, Any] = field(default_factory=dict)
    intent: str | None = None


def _summarize_result(result: QueryResult) -> str:
    if result.error:
        return f"error: {result.error}"
    preview = result.rows[:3]
    return f"rows={result.row_count} cols={result.columns} preview={preview}"


def _slots_to_nl(state: ConversationState) -> str:
    s = state.slots
    parts = []
    for name in (
        "metric",
        "district",
        "state",
        "season",
        "crop",
        "irrigation",
        "soil_type",
        "reading_type",
        "severity",
        "category",
    ):
        val = getattr(s, name)
        if val:
            parts.append(f"{name}={val}")
    if s.group_by:
        parts.append(f"group_by={','.join(s.group_by)}")
    if s.filters:
        parts.append(f"filters={s.filters}")
    if s.active_farmers_only:
        parts.append("active_farmers_only=true")
    return "; ".join(parts) if parts else "(none)"


class Agent:
    def __init__(
        self,
        llm: LLMClient | None = None,
        use_llm_intent: bool | None = None,
        database_url: str | None = None,
    ) -> None:
        self.llm = llm or LLMClient()
        # Default OFF: heuristics cover follow-up/correct/refuse; saves a full LLM round-trip
        if use_llm_intent is None:
            use_llm_intent = os.environ.get("USE_LLM_INTENT", "0") == "1"
        self.use_llm_intent = use_llm_intent
        self.database_url = database_url
        self.state = ConversationState()
        self.max_retries = int(os.environ.get("SQL_MAX_RETRIES", "2"))
        self.max_fewshots = int(os.environ.get("SQL_FEWSHOT_COUNT", "3"))

    def reset(self) -> None:
        self.state = ConversationState()

    def handle(self, user_message: str) -> TurnResult:
        t0 = time.perf_counter()
        msg = user_message.strip()
        if not msg:
            return TurnResult(
                status="error",
                message="Empty question.",
                state_snapshot=self.state.snapshot(),
                latency_ms=0,
            )

        if is_destructive_attempt(msg):
            return TurnResult(
                status="refused",
                message="Refused: destructive SQL/operations are blocked by guardrails.",
                state_snapshot=self.state.snapshot(),
                latency_ms=(time.perf_counter() - t0) * 1000,
                intent="refuse",
            )

        intent = classify_intent(
            msg,
            self.state,
            llm=self.llm if self.use_llm_intent else None,
            use_llm=self.use_llm_intent,
        )

        if intent.intent == "refuse":
            self.state.last_intent = "refuse"
            self.state.turn_count += 1
            return TurnResult(
                status="refused",
                message=intent.refusal_reason
                or "This cannot be answered from the agricultural schema.",
                state_snapshot=self.state.snapshot(),
                latency_ms=(time.perf_counter() - t0) * 1000,
                intent="refuse",
            )

        if intent.intent == "clarify":
            key = intent.clarified_key or "generic"
            # Keep partial slots so the answer can complete the query later
            if intent.slots:
                partial = Slots(
                    metric=intent.slots.get("metric"),
                    district=intent.slots.get("district"),
                    state=intent.slots.get("state"),
                    season=intent.slots.get("season"),
                    crop=intent.slots.get("crop"),
                    irrigation=intent.slots.get("irrigation"),
                    soil_type=intent.slots.get("soil_type"),
                    reading_type=intent.slots.get("reading_type"),
                    severity=intent.slots.get("severity"),
                    category=intent.slots.get("category"),
                    group_by=intent.slots.get("group_by") or [],
                    filters=intent.slots.get("filters") or {},
                    active_farmers_only=intent.slots.get("active_farmers_only"),
                )
                self.state.slots = self.state.slots.merge(partial)
            self.state.pending_clarification = intent.clarification_question
            if key not in self.state.clarified_keys:
                self.state.clarified_keys.append(key)
            self.state.last_intent = "clarify"
            self.state.turn_count += 1
            return TurnResult(
                status="clarify",
                message=intent.clarification_question
                or "Could you clarify your question?",
                state_snapshot=self.state.snapshot(),
                latency_ms=(time.perf_counter() - t0) * 1000,
                intent="clarify",
            )

        # Apply state transitions
        slot_updates = dict(intent.slots or {})
        if intent.clarified_key:
            slot_updates["clarified_key"] = intent.clarified_key
        mapped = intent.intent
        if mapped == "topic_change":
            mapped = "topic_change"
        self.state.apply_intent(mapped, slot_updates)

        # Generate SQL
        tokens_prompt = 0
        tokens_completion = 0
        try:
            sql_text, pt, ct = self._generate_sql(msg)
            tokens_prompt += pt
            tokens_completion += ct
        except Exception as exc:  # noqa: BLE001
            return TurnResult(
                status="error",
                message=f"SQL generation failed: {exc}",
                state_snapshot=self.state.snapshot(),
                latency_ms=(time.perf_counter() - t0) * 1000,
                intent=intent.intent,
                prompt_tokens=tokens_prompt,
                completion_tokens=tokens_completion,
            )

        retries = 0
        status = "ok"
        last_error = None
        normalized_sql = None
        result: QueryResult | None = None

        while True:
            try:
                guarded = validate_and_normalize(sql_text)
                normalized_sql = guarded.sql
            except GuardrailError as exc:
                last_error = str(exc)
                if retries >= self.max_retries:
                    break
                sql_text, pt, ct = self._repair_sql(msg, sql_text, last_error)
                tokens_prompt += pt
                tokens_completion += ct
                retries += 1
                status = "retried"
                continue

            result = execute_sql(normalized_sql, database_url=self.database_url)
            if result.error is None:
                break
            last_error = result.error
            if retries >= self.max_retries:
                break
            sql_text, pt, ct = self._repair_sql(msg, normalized_sql, last_error)
            tokens_prompt += pt
            tokens_completion += ct
            retries += 1
            status = "retried"

        latency = (time.perf_counter() - t0) * 1000
        if result is None or result.error:
            return TurnResult(
                status="error",
                message=f"Could not execute a valid query. Last error: {last_error}",
                sql=normalized_sql or sql_text,
                retries=retries,
                latency_ms=latency,
                prompt_tokens=tokens_prompt,
                completion_tokens=tokens_completion,
                state_snapshot=self.state.snapshot(),
                intent=intent.intent,
            )

        self.state.last_sql = normalized_sql
        self.state.last_result_summary = _summarize_result(result)
        return TurnResult(
            status=status,
            message=f"Returned {result.row_count} row(s).",
            sql=normalized_sql,
            columns=result.columns,
            rows=result.rows,
            retries=retries,
            latency_ms=latency,
            prompt_tokens=tokens_prompt,
            completion_tokens=tokens_completion,
            state_snapshot=self.state.snapshot(),
            intent=intent.intent,
        )

    def _fewshot_excerpt(self) -> str:
        """Use first N examples only to cut prompt tokens / prefill time."""
        full = load_prompt("fewshot_sql.txt").strip()
        if self.max_fewshots <= 0:
            return ""
        parts = full.split("\n\nExample ")
        if len(parts) == 1:
            return full
        # parts[0] starts with "Example 1..."; rest are "2...", "3..."
        n = min(self.max_fewshots, len(parts))
        chosen = [parts[0]] + [f"Example {p}" for p in parts[1:n]]
        return "\n\n".join(chosen)

    def _generate_sql(self, user_message: str) -> tuple[str, int, int]:
        system = load_prompt("system_sql.txt")
        fewshot = self._fewshot_excerpt()
        schema = get_schema_digest()
        last_sql = self.state.last_sql or "(none)"
        # Keep last_sql short in prompt
        if len(last_sql) > 800:
            last_sql = last_sql[:800] + "…"
        user = (
            f"{fewshot}\n\n"
            f"SCHEMA:\n{schema}\n\n"
            f"SLOTS: {_slots_to_nl(self.state)}\n"
            f"LAST_SQL:\n{last_sql}\n\n"
            f"QUESTION: {user_message}\n\n"
            "Return one PostgreSQL SELECT only."
        )
        resp = self.llm.complete_detailed(
            system=system, user=user, temperature=0.0, num_predict=256
        )
        return resp.text, resp.prompt_tokens, resp.completion_tokens

    def _repair_sql(self, question: str, bad_sql: str, error: str) -> tuple[str, int, int]:
        system = load_prompt("repair_sql.txt")
        user = build_repair_user_message(
            question=question,
            bad_sql=bad_sql,
            error=error,
            schema_digest=get_schema_digest(),
        )
        resp = self.llm.complete_detailed(
            system=system, user=user, temperature=0.0, num_predict=256
        )
        return resp.text, resp.prompt_tokens, resp.completion_tokens
