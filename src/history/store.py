"""Persist chat sessions and turns (uses writable DATABASE_URL)."""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

MAX_STORED_ROWS = 100


def writer_url() -> str:
    return os.environ.get(
        "DATABASE_URL",
        "postgresql://agri:agri@localhost:5432/agri",
    )


def serialize_cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "as_tuple"):  # Decimal
        return float(value)
    return str(value)


def cap_result_rows(
    columns: list[str] | None,
    rows: list[tuple[Any, ...]] | None,
    *,
    limit: int = MAX_STORED_ROWS,
) -> tuple[list[str] | None, list[list[Any]] | None]:
    if columns is None:
        return None, None
    if not rows:
        return list(columns), []
    capped = [
        [serialize_cell(c) for c in row] for row in rows[:limit]
    ]
    return list(columns), capped


@dataclass
class SessionInfo:
    id: str
    user_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime


@dataclass
class TurnInfo:
    turn_index: int
    user_input: str
    assistant_message: str | None
    sql_text: str | None
    status: str
    intent: str | None
    result_columns: list[str] | None
    result_rows: list[list[Any]] | None
    state_snapshot: dict[str, Any] | None
    latency_ms: float | None
    created_at: datetime | None = None


def create_session(user_id: str, title: str | None = None) -> str:
    session_id = str(uuid.uuid4())
    trimmed = (title or "New chat")[:120]
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_session (id, user_id, title)
                VALUES (%s, %s, %s)
                """,
                (session_id, user_id, trimmed),
            )
        conn.commit()
    return session_id


def touch_session(session_id: str, title: str | None = None) -> None:
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor() as cur:
            if title:
                cur.execute(
                    """
                    UPDATE chat_session
                    SET updated_at = NOW(), title = COALESCE(NULLIF(title, ''), %s)
                    WHERE id = %s
                    """,
                    (title[:120], session_id),
                )
            else:
                cur.execute(
                    "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                    (session_id,),
                )
        conn.commit()


def next_turn_index(session_id: str) -> int:
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COALESCE(MAX(turn_index), 0) + 1 FROM chat_turn WHERE session_id = %s",
                (session_id,),
            )
            return int(cur.fetchone()[0])


def append_turn(
    session_id: str,
    *,
    user_input: str,
    assistant_message: str | None,
    sql_text: str | None,
    status: str,
    intent: str | None = None,
    result_columns: list[str] | None = None,
    result_rows: list[tuple[Any, ...]] | None = None,
    state_snapshot: dict[str, Any] | None = None,
    latency_ms: float | None = None,
    turn_index: int | None = None,
) -> int:
    cols, rows = cap_result_rows(result_columns, result_rows)
    idx = turn_index if turn_index is not None else next_turn_index(session_id)
    title = user_input.strip()[:120] if user_input else None
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_turn (
                    session_id, turn_index, user_input, assistant_message, sql_text,
                    status, intent, result_columns, result_rows, state_snapshot, latency_ms
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                """,
                (
                    session_id,
                    idx,
                    user_input,
                    assistant_message,
                    sql_text,
                    status,
                    intent,
                    Jsonb(cols) if cols is not None else None,
                    Jsonb(rows) if rows is not None else None,
                    Jsonb(state_snapshot) if state_snapshot is not None else None,
                    latency_ms,
                ),
            )
            if idx == 1 and title:
                cur.execute(
                    """
                    UPDATE chat_session
                    SET updated_at = NOW(), title = %s
                    WHERE id = %s
                    """,
                    (title, session_id),
                )
            else:
                cur.execute(
                    "UPDATE chat_session SET updated_at = NOW() WHERE id = %s",
                    (session_id,),
                )
        conn.commit()
    return idx


def list_sessions(user_id: str, *, limit: int = 50) -> list[SessionInfo]:
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT id, user_id, title, created_at, updated_at
                FROM chat_session
                WHERE user_id = %s
                ORDER BY updated_at DESC
                LIMIT %s
                """,
                (user_id, limit),
            )
            rows = cur.fetchall()
    return [
        SessionInfo(
            id=str(r["id"]),
            user_id=r["user_id"],
            title=r["title"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )
        for r in rows
    ]


def load_turns(session_id: str) -> list[TurnInfo]:
    with psycopg.connect(writer_url()) as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT turn_index, user_input, assistant_message, sql_text, status, intent,
                       result_columns, result_rows, state_snapshot, latency_ms, created_at
                FROM chat_turn
                WHERE session_id = %s
                ORDER BY turn_index ASC
                """,
                (session_id,),
            )
            rows = cur.fetchall()
    out: list[TurnInfo] = []
    for r in rows:
        cols = r["result_columns"]
        rrows = r["result_rows"]
        snap = r["state_snapshot"]
        if isinstance(cols, str):
            cols = json.loads(cols)
        if isinstance(rrows, str):
            rrows = json.loads(rrows)
        if isinstance(snap, str):
            snap = json.loads(snap)
        out.append(
            TurnInfo(
                turn_index=r["turn_index"],
                user_input=r["user_input"],
                assistant_message=r["assistant_message"],
                sql_text=r["sql_text"],
                status=r["status"],
                intent=r["intent"],
                result_columns=cols,
                result_rows=rrows,
                state_snapshot=snap,
                latency_ms=r["latency_ms"],
                created_at=r["created_at"],
            )
        )
    return out


def restore_agent_state(agent_state: Any, snapshot: dict[str, Any] | None) -> None:
    """Hydrate ConversationState from a stored snapshot."""
    if not snapshot:
        return
    from src.agent.state import Slots

    agent_state.topic_id = snapshot.get("topic_id") or agent_state.topic_id
    slots = snapshot.get("slots") or {}
    agent_state.slots = Slots(
        metric=slots.get("metric"),
        district=slots.get("district"),
        state=slots.get("state"),
        season=slots.get("season"),
        crop=slots.get("crop"),
        irrigation=slots.get("irrigation"),
        soil_type=slots.get("soil_type"),
        reading_type=slots.get("reading_type"),
        severity=slots.get("severity"),
        category=slots.get("category"),
        group_by=slots.get("group_by") or [],
        filters=slots.get("filters") or {},
        active_farmers_only=slots.get("active_farmers_only"),
    )
    agent_state.pending_clarification = snapshot.get("pending_clarification")
    agent_state.last_sql = snapshot.get("last_sql")
    agent_state.last_result_summary = snapshot.get("last_result_summary")
    agent_state.last_intent = snapshot.get("last_intent")
    agent_state.turn_count = int(snapshot.get("turn_count") or 0)
    agent_state.clarified_keys = list(snapshot.get("clarified_keys") or [])
