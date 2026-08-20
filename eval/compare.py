"""Result-set comparison: order/alias insensitive."""

from __future__ import annotations

from typing import Any, Sequence


def normalize_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, float):
        return round(v, 6)
    # Decimal
    if hasattr(v, "as_tuple") and hasattr(v, "quantize"):
        return round(float(v), 6)
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="replace")
    return v


def normalize_rows(
    rows: Sequence[Sequence[Any]],
    *,
    sort: bool = True,
) -> list[tuple[Any, ...]]:
    normed = [tuple(normalize_value(c) for c in row) for row in rows]
    if sort:
        try:
            normed.sort()
        except TypeError:
            normed = sorted(normed, key=lambda r: tuple(str(x) for x in r))
    return normed


def results_equal(
    rows_a: Sequence[Sequence[Any]],
    rows_b: Sequence[Sequence[Any]],
    *,
    ignore_order: bool = True,
) -> bool:
    """Compare result sets ignoring column aliases; optionally ignore row order."""
    a = normalize_rows(rows_a, sort=ignore_order)
    b = normalize_rows(rows_b, sort=ignore_order)
    return a == b
