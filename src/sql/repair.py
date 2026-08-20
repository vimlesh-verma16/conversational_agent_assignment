"""Helpers for bounded SQL repair prompts."""

from __future__ import annotations


def build_repair_user_message(
    *,
    question: str,
    bad_sql: str,
    error: str,
    schema_digest: str,
) -> str:
    return (
        f"SCHEMA:\n{schema_digest}\n\n"
        f"USER QUESTION:\n{question}\n\n"
        f"PREVIOUS SQL:\n{bad_sql}\n\n"
        f"DATABASE ERROR:\n{error}\n\n"
        "Fix the SQL. Return ONLY a single PostgreSQL SELECT statement."
    )
