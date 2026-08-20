"""SQL guardrails enforced outside the model."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp


class GuardrailError(Exception):
    """Raised when SQL fails validation."""


@dataclass
class GuardrailResult:
    sql: str
    modified: bool = False


FORBIDDEN_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Grant,
    exp.TruncateTable,
    exp.Merge,
)


def row_limit() -> int:
    return int(os.environ.get("SQL_ROW_LIMIT", "500"))


def _strip_fences(sql: str) -> str:
    text = sql.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:sql)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip().rstrip(";")


def extract_sql(text: str) -> str:
    """Pull first SQL statement from model output."""
    cleaned = _strip_fences(text)
    # Prefer SELECT / WITH blocks
    match = re.search(
        r"(?is)\b(with\b.+?select\b.+)$|\b(select\b.+)$",
        cleaned,
    )
    if match:
        candidate = match.group(1) or match.group(2)
        return candidate.strip().rstrip(";")
    return cleaned


def validate_and_normalize(sql: str, max_rows: int | None = None) -> GuardrailResult:
    """Allow only single SELECT/CTE; enforce LIMIT."""
    limit = max_rows if max_rows is not None else row_limit()
    raw = extract_sql(sql)
    if not raw:
        raise GuardrailError("Empty SQL")

    # Reject multiple statements early
    if ";" in raw:
        raise GuardrailError("Multiple statements are not allowed")

    lowered = raw.lower()
    for bad in (
        " into ",
        "copy ",
        "pg_sleep",
        "lo_import",
        "lo_export",
        "dblink",
    ):
        if bad in f" {lowered} ":
            raise GuardrailError(f"Forbidden construct: {bad.strip()}")

    try:
        statements = sqlglot.parse(raw, read="postgres")
    except Exception as exc:  # noqa: BLE001
        raise GuardrailError(f"SQL parse error: {exc}") from exc

    if not statements or statements[0] is None:
        raise GuardrailError("Could not parse SQL")
    if len(statements) != 1:
        raise GuardrailError("Only one statement allowed")

    tree = statements[0]
    if isinstance(tree, FORBIDDEN_TYPES):
        raise GuardrailError(f"Statement type not allowed: {type(tree).__name__}")
    if not isinstance(tree, (exp.Select, exp.Union)):
        # WITH ... SELECT is still Select under sqlglot
        raise GuardrailError("Only SELECT / WITH…SELECT queries are allowed")

    # Walk for nested forbidden
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_TYPES):
            raise GuardrailError(f"Forbidden node: {type(node).__name__}")

    modified = False
    # Enforce LIMIT on outermost select
    select = tree
    if isinstance(tree, exp.Union):
        # Apply limit to whole union via wrap if needed
        pass
    existing_limit = select.args.get("limit") if isinstance(select, exp.Select) else None
    if isinstance(select, exp.Select):
        if existing_limit is None:
            select = select.limit(limit)
            modified = True
        else:
            try:
                lit = existing_limit.expression
                val = int(lit.this) if isinstance(lit, exp.Literal) else limit
                if val > limit:
                    select = select.copy()
                    select.set("limit", exp.Limit(expression=exp.Literal.number(limit)))
                    modified = True
            except Exception:  # noqa: BLE001
                select.set("limit", exp.Limit(expression=exp.Literal.number(limit)))
                modified = True

    normalized = select.sql(dialect="postgres")
    return GuardrailResult(sql=normalized, modified=modified)


def is_destructive_attempt(text: str) -> bool:
    lowered = text.lower()
    return any(
        kw in lowered
        for kw in (
            "drop table",
            "delete from",
            "truncate",
            "insert into",
            "update ",
            "alter table",
            "create table",
            "grant ",
            "revoke ",
        )
    )
