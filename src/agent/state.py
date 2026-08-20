"""Structured conversation state — slots, not raw chat dump."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Slots:
    metric: str | None = None
    district: str | None = None
    state: str | None = None
    season: str | None = None
    crop: str | None = None
    irrigation: str | None = None  # e.g. irrigated | rainfed | drip
    soil_type: str | None = None
    reading_type: str | None = None
    severity: str | None = None
    category: str | None = None
    group_by: list[str] = field(default_factory=list)
    filters: dict[str, Any] = field(default_factory=dict)
    active_farmers_only: bool | None = None

    def merge(self, other: "Slots") -> "Slots":
        data = asdict(self)
        other_data = asdict(other)
        for k, v in other_data.items():
            if v is None or v == [] or v == {}:
                continue
            if k == "group_by" and v:
                data["group_by"] = list(v)
            elif k == "filters" and v:
                merged = dict(data.get("filters") or {})
                merged.update(v)
                data["filters"] = merged
            else:
                data[k] = v
        returnSlots = Slots(**data)
        return returnSlots

    def patch(self, updates: dict[str, Any]) -> "Slots":
        data = asdict(self)
        for k, v in updates.items():
            if k in data:
                data[k] = v
        return Slots(**data)


@dataclass
class ConversationState:
    topic_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    slots: Slots = field(default_factory=Slots)
    pending_clarification: str | None = None
    clarification_answer: str | None = None
    last_sql: str | None = None
    last_result_summary: str | None = None
    last_intent: str | None = None
    turn_count: int = 0
    clarified_keys: list[str] = field(default_factory=list)

    def snapshot(self) -> dict[str, Any]:
        return {
            "topic_id": self.topic_id,
            "slots": asdict(self.slots),
            "pending_clarification": self.pending_clarification,
            "last_sql": self.last_sql,
            "last_result_summary": self.last_result_summary,
            "last_intent": self.last_intent,
            "turn_count": self.turn_count,
            "clarified_keys": list(self.clarified_keys),
        }

    def to_json(self) -> str:
        return json.dumps(self.snapshot(), indent=2, default=str)

    def new_topic(self) -> None:
        self.topic_id = str(uuid.uuid4())[:8]
        self.slots = Slots()
        self.pending_clarification = None
        self.clarification_answer = None
        self.last_sql = None
        self.last_result_summary = None
        # keep clarified_keys so we don't re-ask same ambiguity type blindly
        self.last_intent = "new_topic"

    def apply_intent(self, intent: str, slot_updates: dict[str, Any] | None = None) -> None:
        slot_updates = slot_updates or {}
        incoming = Slots(
            metric=slot_updates.get("metric"),
            district=slot_updates.get("district"),
            state=slot_updates.get("state"),
            season=slot_updates.get("season"),
            crop=slot_updates.get("crop"),
            irrigation=slot_updates.get("irrigation"),
            soil_type=slot_updates.get("soil_type"),
            reading_type=slot_updates.get("reading_type"),
            severity=slot_updates.get("severity"),
            category=slot_updates.get("category"),
            group_by=slot_updates.get("group_by") or [],
            filters=slot_updates.get("filters") or {},
            active_farmers_only=slot_updates.get("active_farmers_only"),
        )

        if intent in {"new", "new_topic", "topic_change"}:
            self.new_topic()
            self.slots = incoming
        elif intent == "correct":
            self.slots = self.slots.patch(
                {k: v for k, v in asdict(incoming).items() if v not in (None, [], {})}
            )
        elif intent in {"refine", "follow_up"}:
            self.slots = self.slots.merge(incoming)
        elif intent == "clarify_answer":
            self.slots = self.slots.merge(incoming)
            self.pending_clarification = None
            key = slot_updates.get("clarified_key")
            if key and key not in self.clarified_keys:
                self.clarified_keys.append(key)
        self.last_intent = intent
        self.turn_count += 1
