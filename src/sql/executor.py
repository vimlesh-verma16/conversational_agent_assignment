"""Execute validated SQL against read-only Postgres."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import tuple_row


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    row_count: int
    error: str | None = None


def readonly_url() -> str:
    return os.environ.get(
        "READONLY_DATABASE_URL",
        os.environ.get(
            "DATABASE_URL",
            "postgresql://app_readonly:readonly@localhost:5432/agri",
        ),
    )


def statement_timeout_ms() -> int:
    return int(os.environ.get("SQL_STATEMENT_TIMEOUT_MS", "15000"))


def execute_sql(sql: str, database_url: str | None = None) -> QueryResult:
    url = database_url or readonly_url()
    timeout = statement_timeout_ms()
    try:
        with psycopg.connect(url) as conn:
            with conn.cursor(row_factory=tuple_row) as cur:
                cur.execute(f"SET LOCAL statement_timeout = {timeout}")
                cur.execute(sql)
                if cur.description is None:
                    return QueryResult(columns=[], rows=[], row_count=0)
                columns = [d.name for d in cur.description]
                rows = list(cur.fetchall())
                return QueryResult(columns=columns, rows=rows, row_count=len(rows))
    except Exception as exc:  # noqa: BLE001
        return QueryResult(columns=[], rows=[], row_count=0, error=str(exc))
