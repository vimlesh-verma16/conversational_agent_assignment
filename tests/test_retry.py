"""Unit tests for retry / repair budgeting in orchestrator."""

from src.agent.orchestrator import Agent
from src.sql.repair import build_repair_user_message


class BoomLLM:
    def complete_detailed(self, **kwargs):
        class R:
            text = "SELECT * FROM not_a_real_table_xyz"
            prompt_tokens = 1
            completion_tokens = 1

        return R()

    def complete(self, **kwargs):
        return self.complete_detailed(**kwargs).text


def test_repair_message_contains_error():
    msg = build_repair_user_message(
        question="count farmers",
        bad_sql="SELECT x FROM y",
        error="column x does not exist",
        schema_digest="farmer(id)",
    )
    assert "column x does not exist" in msg
    assert "SELECT x FROM y" in msg


def test_max_retries_env(monkeypatch):
    monkeypatch.setenv("SQL_MAX_RETRIES", "1")
    agent = Agent(llm=BoomLLM(), use_llm_intent=False)
    assert agent.max_retries == 1


def test_guardrail_then_state_untouched_on_refuse():
    agent = Agent(llm=BoomLLM(), use_llm_intent=False)
    result = agent.handle("DROP TABLE farmer")
    assert result.status == "refused"
    assert result.intent == "refuse"
