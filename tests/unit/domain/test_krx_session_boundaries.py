"""`domain.services.krx_session`: regular-session boundaries of the prior-close gate (R17/R18)."""

import datetime as dt
from decimal import Decimal

from daytrade_it.domain.services.krx_session import (
    AFTERMARKET_FROM,
    REGULAR_END,
    REGULAR_OPEN,
    last_regular_closes,
)

DAY = dt.date(2026, 10, 14)
PREV = dt.date(2026, 10, 13)


def _bar(hh: int, mm: int, close: object = 100.0, *, code: str = "005930", day: dt.date = PREV):
    return (code, dt.datetime.combine(day, dt.time(hh, mm)), close)


def test_boundary_constants() -> None:
    assert REGULAR_OPEN == dt.time(9, 0)
    assert REGULAR_END == dt.time(15, 33)
    assert AFTERMARKET_FROM == dt.date(2026, 9, 14)


def test_empty_rows_give_empty_mapping() -> None:
    assert last_regular_closes([], DAY) == {}


def test_open_bar_at_0900_is_regular() -> None:
    assert last_regular_closes([_bar(9, 0, 1.0)], DAY) == {"005930": (1.0, PREV)}


def test_pre_open_bar_at_0859_is_excluded() -> None:
    assert last_regular_closes([_bar(8, 59, 1.0)], DAY) == {}


def test_vi_extended_close_at_1532_is_regular_and_1533_is_not() -> None:
    rows = [_bar(15, 32, 2.0), _bar(15, 33, 3.0)]
    assert last_regular_closes(rows, DAY) == {"005930": (2.0, PREV)}


def test_after_market_only_code_is_absent() -> None:
    rows = [_bar(16, 0, 5.0, code="000660"), _bar(19, 59, 6.0, code="000660")]
    assert last_regular_closes(rows, DAY) == {}


def test_bars_on_or_after_the_day_are_excluded() -> None:
    rows = [_bar(10, 0, 7.0, day=DAY), _bar(10, 0, 8.0, day=DAY + dt.timedelta(days=1))]
    assert last_regular_closes(rows, DAY) == {}


def test_latest_regular_bar_wins_regardless_of_row_order() -> None:
    older = _bar(15, 30, 1.0, day=PREV - dt.timedelta(days=1))
    newer = _bar(10, 0, 2.0)
    expected = {"005930": (2.0, PREV)}
    assert last_regular_closes([older, newer], DAY) == expected
    assert last_regular_closes([newer, older], DAY) == expected


def test_duplicate_timestamp_keeps_the_first_row_seen() -> None:
    rows = [_bar(15, 30, 1.0), _bar(15, 30, 2.0)]
    assert last_regular_closes(rows, DAY) == {"005930": (1.0, PREV)}


def test_codes_are_tracked_independently_and_close_type_is_preserved() -> None:
    rows = iter(
        [
            _bar(15, 30, Decimal("252500"), code="005930"),
            _bar(14, 0, Decimal("1745000"), code="000660"),
            _bar(19, 0, Decimal("999"), code="000660"),
        ]
    )
    out = last_regular_closes(rows, DAY)
    assert out == {
        "005930": (Decimal("252500"), PREV),
        "000660": (Decimal("1745000"), PREV),
    }
    assert isinstance(out["005930"][0], Decimal)
