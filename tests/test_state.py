"""Unit tests for conversation state."""

from src.agent.state import ConversationState, Slots


def test_new_topic_clears_slots():
    state = ConversationState()
    state.apply_intent("new", {"district": "Belgaum", "season": "kharif", "metric": "avg_actual_yield"})
    assert state.slots.district == "Belgaum"
    state.apply_intent("topic_change", {"metric": "agent_count"})
    assert state.slots.district is None
    assert state.slots.metric == "agent_count"
    assert state.last_sql is None


def test_refine_merges_slots():
    state = ConversationState()
    state.apply_intent("new", {"district": "Belgaum", "season": "kharif"})
    state.apply_intent("refine", {"irrigation": "irrigated"})
    assert state.slots.district == "Belgaum"
    assert state.slots.season == "kharif"
    assert state.slots.irrigation == "irrigated"


def test_correct_patches_season():
    state = ConversationState()
    state.apply_intent("new", {"district": "Mandya", "season": "kharif", "crop": "paddy"})
    state.apply_intent("correct", {"season": "rabi"})
    assert state.slots.season == "rabi"
    assert state.slots.district == "Mandya"
    assert state.slots.crop == "paddy"


def test_follow_up_replaces_district():
    state = ConversationState()
    state.apply_intent("new", {"district": "Belgaum", "season": "kharif"})
    state.apply_intent("follow_up", {"district": "Dharwad"})
    assert state.slots.district == "Dharwad"
    assert state.slots.season == "kharif"


def test_snapshot_json():
    state = ConversationState()
    state.apply_intent("new", {"district": "Mysore"})
    snap = state.snapshot()
    assert "topic_id" in snap
    assert snap["slots"]["district"] == "Mysore"
