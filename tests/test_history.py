"""Unit tests for chat history helpers (no DB required)."""

from src.agent.state import ConversationState
from src.history.store import cap_result_rows, restore_agent_state, serialize_cell
from decimal import Decimal
from datetime import date


def test_serialize_cell_types():
    assert serialize_cell(None) is None
    assert serialize_cell(Decimal("1.5")) == 1.5
    assert serialize_cell(date(2024, 1, 2)) == "2024-01-02"
    assert serialize_cell("x") == "x"


def test_cap_result_rows():
    cols, rows = cap_result_rows(
        ["a", "b"],
        [(i, i * 2) for i in range(150)],
        limit=100,
    )
    assert cols == ["a", "b"]
    assert len(rows) == 100
    assert rows[0] == [0, 0]


def test_cap_empty():
    cols, rows = cap_result_rows(["a"], [])
    assert cols == ["a"]
    assert rows == []


def test_restore_agent_state():
    state = ConversationState()
    snap = {
        "topic_id": "abc123",
        "slots": {"district": "Belgaum", "season": "kharif", "metric": "avg_actual_yield"},
        "pending_clarification": None,
        "last_sql": "SELECT 1",
        "last_result_summary": "rows=1",
        "last_intent": "follow_up",
        "turn_count": 3,
        "clarified_keys": ["yield_season"],
    }
    restore_agent_state(state, snap)
    assert state.topic_id == "abc123"
    assert state.slots.district == "Belgaum"
    assert state.slots.season == "kharif"
    assert state.last_sql == "SELECT 1"
    assert state.turn_count == 3
    assert state.clarified_keys == ["yield_season"]


def test_restore_none_noop():
    state = ConversationState()
    before = state.topic_id
    restore_agent_state(state, None)
    assert state.topic_id == before
