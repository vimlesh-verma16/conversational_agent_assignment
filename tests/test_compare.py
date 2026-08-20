"""Unit tests for result comparison."""

from decimal import Decimal

from eval.compare import normalize_rows, results_equal


def test_order_insensitive():
    a = [(2, "b"), (1, "a")]
    b = [(1, "a"), (2, "b")]
    assert results_equal(a, b)


def test_decimal_and_float():
    a = [(Decimal("1.2300001"),)]
    b = [(1.23,)]
    assert results_equal(a, b)


def test_mismatch():
    assert not results_equal([(1,)], [(2,)])


def test_normalize_sort():
    rows = normalize_rows([(3,), (1,), (2,)])
    assert rows == [(1,), (2,), (3,)]
