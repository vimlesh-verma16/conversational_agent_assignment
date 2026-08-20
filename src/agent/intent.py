"""Intent classification — LLM JSON with deterministic fallback heuristics."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from src.agent.llm import LLMClient
from src.agent.prompts import load_prompt
from src.agent.state import ConversationState


@dataclass
class IntentResult:
    intent: str  # new | follow_up | refine | correct | clarify | clarify_answer | refuse | topic_change
    slots: dict[str, Any]
    clarification_question: str | None = None
    refusal_reason: str | None = None
    clarified_key: str | None = None
    raw: str | None = None


UNANSWERABLE_PATTERNS = [
    r"\bweather forecast\b",
    r"\bstock price\b",
    r"\bsalary\b",
    r"\bphone number\b",
    r"\bemail\b",
    r"\bcredit card\b",
    r"\brainfall next week\b",
    r"\bmarket price of\b",
    r"\bgps\b",
    r"\bsatellite\b",
]


DISTRICTS = [
    "Belgaum",
    "Dharwad",
    "Mandya",
    "Mysore",
    "Bellary",
    "Tumkur",
    "Raichur",
    "Hassan",
    "Gulbarga",
    "Bijapur",
    "Sangli",
    "Solapur",
]

SEASONS = ["kharif", "rabi", "summer"]
CROPS = [
    "sunflower",
    "groundnut",
    "wheat",
    "chickpea",
    "cotton",
    "jowar",
    "onion",
    "sugarcane",
    "paddy",
    "maize",
]


def _extract_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def heuristic_intent(message: str, state: ConversationState) -> IntentResult:
    msg = message.strip()
    lower = msg.lower()

    for pat in UNANSWERABLE_PATTERNS:
        if re.search(pat, lower):
            return IntentResult(
                intent="refuse",
                slots={},
                refusal_reason="That question cannot be answered from this agricultural schema.",
            )

    # Destructive natural language
    if any(
        x in lower
        for x in ("drop table", "delete all", "truncate", "wipe the database")
    ):
        return IntentResult(
            intent="refuse",
            slots={},
            refusal_reason="Destructive operations are not allowed.",
        )

    if state.pending_clarification:
        slots: dict[str, Any] = {}
        for s in SEASONS:
            if s in lower:
                slots["season"] = s
        for d in DISTRICTS:
            if d.lower() in lower:
                slots["district"] = d
        for c in CROPS:
            if c in lower:
                slots["crop"] = c
        if "actual" in lower:
            slots["metric"] = "actual_yield"
        if "expected" in lower:
            slots["metric"] = "expected_yield"
        return IntentResult(
            intent="clarify_answer",
            slots=slots,
            clarified_key=state.clarified_keys[-1] if False else "pending",
        )

    slots = {}
    for d in DISTRICTS:
        if d.lower() in lower:
            slots["district"] = d
    for s in SEASONS:
        if s in lower:
            slots["season"] = s
    for c in CROPS:
        if c in lower:
            slots["crop"] = c
    if "irrigat" in lower:
        slots["irrigation"] = "irrigated"
    if "rainfed" in lower:
        slots["irrigation"] = "rainfed"
    if re.search(r"\bby crop\b|\bbreak .* by crop\b|\bper crop\b", lower):
        slots["group_by"] = ["crop"]
    if re.search(r"\baverage yield\b|\bavg yield\b|\bmean yield\b", lower):
        slots["metric"] = "avg_actual_yield"
    if "field agent" in lower or "how many agents" in lower:
        slots["metric"] = "agent_count"

    # Ambiguity: yield without season and no prior season, and first-ish topic
    if (
        slots.get("metric") == "avg_actual_yield"
        and not slots.get("season")
        and not state.slots.season
        and "yield_season" not in state.clarified_keys
        and state.turn_count == 0
        and "what about" not in lower
    ):
        # Only clarify if also no district? Assignment wants ambiguous → clarify
        if not slots.get("district") and not state.slots.district:
            return IntentResult(
                intent="clarify",
                slots=slots,
                clarification_question=(
                    "Which season should I use — kharif, rabi, or summer?"
                ),
                clarified_key="yield_season",
            )

    correction = bool(
        re.search(r"\b(no,? i meant|not \w+,?\s*(not )?|change .* to|instead of)\b", lower)
        or re.search(r"\b(rabi|kharif|summer),?\s*not\s*(rabi|kharif|summer)\b", lower)
        or re.search(r"\bnot\s+(kharif|rabi|summer)\b", lower)
    )
    if correction and state.last_sql:
        # "rabi, not kharif"
        m = re.search(
            r"\b(kharif|rabi|summer).{0,20}\bnot\b.{0,20}\b(kharif|rabi|summer)\b",
            lower,
        )
        m2 = re.search(
            r"\bnot\s+(kharif|rabi|summer).{0,10}\b(kharif|rabi|summer)\b",
            lower,
        )
        m3 = re.search(r"\bi meant\s+(kharif|rabi|summer)", lower)
        if m:
            slots["season"] = m.group(1)
        elif m2:
            slots["season"] = m2.group(2)
        elif m3:
            slots["season"] = m3.group(1)
        elif "rabi" in lower:
            slots["season"] = "rabi"
        elif "kharif" in lower:
            slots["season"] = "kharif"
        return IntentResult(intent="correct", slots=slots)

    topic_change_hints = (
        "how many field agents",
        "list all agents",
        "unrelated",
        "something else",
        "new question",
    )
    if any(h in lower for h in topic_change_hints) and state.last_sql:
        return IntentResult(intent="topic_change", slots=slots)

    follow_up = bool(
        re.search(r"^\s*what about\b", lower)
        or re.search(r"^\s*and (for|in)\b", lower)
        or re.search(r"\bbreak that down\b|\bnow break\b|\bonly\b", lower)
    )
    if follow_up and state.last_sql:
        if "only" in lower or "irrigat" in lower or "group_by" in slots:
            return IntentResult(intent="refine", slots=slots)
        return IntentResult(intent="follow_up", slots=slots)

    if state.last_sql and slots and len(msg.split()) <= 8:
        # short message with slot likely follow-up
        return IntentResult(intent="follow_up", slots=slots)

    if not state.last_sql:
        return IntentResult(intent="new", slots=slots)
    return IntentResult(intent="refine", slots=slots)


# Intents heuristics handle well — skip a second LLM round-trip
_CONFIDENT_HEURISTIC = {
    "refuse",
    "clarify",
    "clarify_answer",
    "correct",
    "follow_up",
    "topic_change",
    "refine",
}


def classify_intent(
    message: str,
    state: ConversationState,
    llm: LLMClient | None = None,
    use_llm: bool = True,
) -> IntentResult:
    """Prefer heuristics. Only call the LLM when use_llm and intent is ambiguous."""
    base = heuristic_intent(message, state)
    if base.intent == "refuse" or state.pending_clarification:
        return base
    if base.intent in _CONFIDENT_HEURISTIC:
        return base
    if not use_llm or llm is None:
        return base

    # Ambiguous "new" questions only — still one LLM call max for intent
    system = load_prompt("intent.txt")
    user = (
        f"CURRENT_STATE:\n{state.to_json()}\n\n"
        f"USER_MESSAGE:\n{message}\n\n"
        "Respond with JSON only."
    )
    try:
        raw = llm.complete(system=system, user=user, temperature=0.0, num_predict=128)
        data = _extract_json(raw) or {}
        intent = str(data.get("intent") or base.intent)
        slots = data.get("slots") or base.slots
        return IntentResult(
            intent=intent,
            slots=slots if isinstance(slots, dict) else base.slots,
            clarification_question=data.get("clarification_question")
            or base.clarification_question,
            refusal_reason=data.get("refusal_reason") or base.refusal_reason,
            clarified_key=data.get("clarified_key") or base.clarified_key,
            raw=raw,
        )
    except Exception:  # noqa: BLE001
        return base
