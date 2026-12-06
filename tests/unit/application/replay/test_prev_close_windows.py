"""FrozenPrevCloses: date-window edges, the REGULAR_CLOSE_FROM switch, malformed files."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest

from daytrade_it.application.replay.prev_close import (
    FrozenPrevCloseDB,
    FrozenPrevCloses,
    dump_prev_closes,
    load_prev_closes,
)
from daytrade_it.application.signals.entry_filter import (
    DAILY_FALLBACK,
    KRX_REGULAR,
    LOOKBACK_DAYS,
    REGULAR_CLOSE_FROM,
)
from daytrade_it.domain.value_objects import Ticker

DAY = REGULAR_CLOSE_FROM + dt.timedelta(days=7)
PREV = DAY - dt.timedelta(days=1)
CODE = "005930"


def _frozen(day: dt.date = DAY, **kw: object) -> FrozenPrevCloses:
    return FrozenPrevCloses(day=day, closes={CODE: (Decimal(100), PREV)}, **kw)


# --- the switch -------------------------------------------------------------


def test_regular_no_chase_starts_exactly_on_the_switch_day() -> None:
    assert _frozen(REGULAR_CLOSE_FROM).regular_no_chase
    assert not _frozen(REGULAR_CLOSE_FROM - dt.timedelta(days=1)).regular_no_chase


def test_before_the_switch_frozen_daily_rows_are_ignored() -> None:
    pre = FrozenPrevCloses(
        day=REGULAR_CLOSE_FROM - dt.timedelta(days=1),
        closes={CODE: (Decimal(100), PREV)},
        daily={CODE: (Decimal(1), PREV)},
        krx={CODE: (Decimal(90), PREV)},
    )
    assert pre.daily_input(CODE) == (Decimal(100), PREV)
    assert pre.regular_input(CODE, before=pre.day, lookback_days=LOOKBACK_DAYS) is None
    assert pre.no_chase_fallbacks == []


def test_from_the_switch_frozen_daily_rows_replace_closes() -> None:
    f = _frozen(daily={CODE: (Decimal(98), PREV)})
    assert f.daily_input(CODE) == (Decimal(98), PREV)


def test_from_the_switch_without_daily_field_closes_are_served() -> None:
    assert _frozen().daily_input(CODE) == (Decimal(100), PREV)


# --- daily_input window -----------------------------------------------------


def test_daily_input_window_bounds_are_inclusive() -> None:
    f = _frozen()
    assert f.daily_input(CODE, start=PREV, end=PREV) == (Decimal(100), PREV)
    assert f.daily_input(CODE, start=PREV + dt.timedelta(days=1)) is None
    assert f.daily_input(CODE, end=PREV - dt.timedelta(days=1)) is None


def test_daily_input_unknown_code_is_none() -> None:
    assert _frozen().daily_input("000660") is None


# --- regular_input window ---------------------------------------------------


@pytest.mark.parametrize(
    ("bar_date", "served"),
    [
        (DAY, False),  # the day itself is not a *prior* close
        (PREV, True),
        (DAY - dt.timedelta(days=LOOKBACK_DAYS), True),  # oldest day in the window
        (DAY - dt.timedelta(days=LOOKBACK_DAYS + 1), False),
    ],
)
def test_regular_input_lookback_window(bar_date: dt.date, served: bool) -> None:
    f = _frozen(krx={CODE: (Decimal(95), bar_date)})
    got = f.regular_input(CODE, before=DAY, lookback_days=LOOKBACK_DAYS)
    assert (got is not None) is served


def test_regular_input_unknown_code_is_none() -> None:
    f = _frozen(krx={CODE: (Decimal(95), PREV)})
    assert f.regular_input("000660", before=DAY, lookback_days=LOOKBACK_DAYS) is None


# --- no_chase_basis ---------------------------------------------------------


def test_no_chase_basis_picks_regular_close_on_same_session() -> None:
    f = _frozen(krx={CODE: (Decimal(95), PREV)})
    basis = f.no_chase_basis[CODE]
    assert (basis.price, basis.date, basis.source) == (Decimal("95.0"), PREV, KRX_REGULAR)
    assert f.no_chase_fallbacks == []


def test_code_only_in_krx_is_still_in_the_basis() -> None:
    f = FrozenPrevCloses(day=DAY, closes={}, krx={"000660": (Decimal(50), PREV)})
    assert f.no_chase_prices == {"000660": Decimal("50.0")}


def test_close_outside_the_lookback_window_is_dropped_from_the_basis() -> None:
    stale = DAY - dt.timedelta(days=LOOKBACK_DAYS + 1)
    f = FrozenPrevCloses(day=DAY, closes={CODE: (Decimal(100), stale)})
    assert f.no_chase_basis == {}
    # but `prices` (SimBroker's view) still carries it
    assert f.prices == {CODE: Decimal(100)}


def test_empty_frozen_file_has_no_basis_and_no_prev_session() -> None:
    f = FrozenPrevCloses(day=DAY, closes={})
    assert f.no_chase_basis == {}
    assert f.no_chase_fallbacks == []
    with pytest.raises(ValueError):
        _ = f.prev_session


def test_fallback_code_is_tagged_daily_fallback() -> None:
    f = _frozen()  # no krx row from the switch on
    assert f.no_chase_basis[CODE].source == DAILY_FALLBACK
    assert f.no_chase_fallbacks == [CODE]


# --- FrozenPrevCloseDB ------------------------------------------------------


def test_db_stub_accepts_iso_string_dates() -> None:
    db = FrozenPrevCloseDB(_frozen())
    ticker = Ticker(value=CODE)
    [bar] = db.get_adjusted_daily_bars(ticker, start=PREV.isoformat(), end=PREV.isoformat())
    assert bar.date == PREV
    assert bar.close == 100.0
    assert bar.source == "replay_frozen"
    later = (PREV + dt.timedelta(days=1)).isoformat()
    assert db.get_adjusted_daily_bars(ticker, start=later) == []


def test_db_stub_without_bounds_serves_the_row() -> None:
    db = FrozenPrevCloseDB(_frozen())
    assert len(db.get_adjusted_daily_bars(Ticker(value=CODE))) == 1


def test_db_stub_regular_close_from_the_switch() -> None:
    db = FrozenPrevCloseDB(_frozen(krx={CODE: (Decimal(95), PREV)}))
    ticker = Ticker(value=CODE)
    got = db.get_regular_session_close(ticker, before=DAY, lookback_days=LOOKBACK_DAYS)
    assert got is not None
    assert (got.date, got.close) == (PREV, 95.0)


# --- dump / load ------------------------------------------------------------


def test_dump_creates_parent_directories(tmp_path: Path) -> None:
    path = tmp_path / "a" / "b" / "f.json"
    dump_prev_closes(path, _frozen())
    assert path.exists()
    assert json.loads(path.read_text(encoding="utf-8"))["day"] == DAY.isoformat()


def test_load_minimal_file_defaults_optional_fields(tmp_path: Path) -> None:
    path = tmp_path / "f.json"
    row = {
        "day": DAY.isoformat(),
        "closes": {
            CODE: {"close": "100", "date": PREV.isoformat(), "krx_close": None},
            "000660": {
                "close": "50",
                "date": PREV.isoformat(),
                "krx_close": "49",
                "krx_date": PREV.isoformat(),
            },
        },
    }
    path.write_text(json.dumps(row), encoding="utf-8")
    f = load_prev_closes(path)
    assert f.closes == {CODE: (Decimal("100"), PREV), "000660": (Decimal("50"), PREV)}
    assert f.krx == {"000660": (Decimal("49"), PREV)}
    assert (f.flags, f.missing, f.daily) == ([], [], None)


def test_load_malformed_json_raises(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        load_prev_closes(path)


def test_load_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_prev_closes(tmp_path / "nope.json")


def test_load_file_missing_required_key_raises(tmp_path: Path) -> None:
    path = tmp_path / "f.json"
    path.write_text(json.dumps({"day": DAY.isoformat()}), encoding="utf-8")
    with pytest.raises(KeyError):
        load_prev_closes(path)
