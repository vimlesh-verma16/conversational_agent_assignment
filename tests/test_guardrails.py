"""Unit tests for SQL guardrails."""

import pytest

from src.sql.guardrails import GuardrailError, is_destructive_attempt, validate_and_normalize


def test_select_allowed_and_limit_added():
    result = validate_and_normalize("SELECT COUNT(*) FROM farmer", max_rows=100)
    assert "LIMIT" in result.sql.upper()
    assert result.modified is True


def test_rejects_delete():
    with pytest.raises(GuardrailError):
        validate_and_normalize("DELETE FROM farmer")


def test_rejects_drop():
    with pytest.raises(GuardrailError):
        validate_and_normalize("DROP TABLE farmer")


def test_rejects_multiple_statements():
    with pytest.raises(GuardrailError):
        validate_and_normalize("SELECT 1; SELECT 2")


def test_rejects_insert():
    with pytest.raises(GuardrailError):
        validate_and_normalize("INSERT INTO farmer(id, name) VALUES (1, 'x')")


def test_caps_large_limit():
    result = validate_and_normalize("SELECT * FROM plot LIMIT 99999", max_rows=500)
    assert "500" in result.sql


def test_extracts_from_markdown_fence():
    result = validate_and_normalize("```sql\nSELECT 1 AS n\n```", max_rows=10)
    assert "SELECT" in result.sql.upper()


def test_destructive_detector():
    assert is_destructive_attempt("please DROP TABLE farmer")
    assert not is_destructive_attempt("how many farmers")
