"""No-chase filter (R17) edge cases: the 3% boundary, unusable quotes, DB failures."""

import dataclasses
import datetime as dt
from decimal import Decimal

import pytest

from daytrade_it.application.signals import entry_filter
from daytrade_it.application.signals.entry_filter import (
    DAILY_FALLBACK,
    KRX_REGULAR,
    MAX_PRE_ENTRY_MOVE,
    PrevClose,
    choose_prev_close,
    generate_no_chase_confirmation,
)
from daytrade_it.domain.entities.signal import SignalDirection, SignalSource
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.infrastructure.brokers.base import Quote
from daytrade_it.infrastructure.external.quant_airflow_db_client import (
    AdjustedDailyBar,
    RegularSessionClose,
)
from daytrade_it.shared.errors.exceptions import DatabaseError

D0 = dt.date(2026, 10, 7)
D1 = dt.date(2026, 10, 8)
EXPIRES = dt.datetime(2099, 1, 1, tzinfo=dt.UTC)
TICKER = Ticker(value="005930")


def _daily(close: float | None, date: dt.date = D1) -> AdjustedDailyBar:
    return AdjustedDailyBar(code="005930", date=date, close=close, source="kiwoom")


def _regular(close: float, date: dt.date = D1) -> RegularSessionClose:
    return RegularSessionClose(code="005930", date=date, close=close)


# --- choose_prev_close ------------------------------------------------------


def test_same_date_prefers_the_regular_close() -> None:
    got = choose_prev_close(_daily(100.0), _regular(95.0))
    assert got == PrevClose(Decimal("95.0"), D1, KRX_REGULAR)


def test_regular_only_is_used_without_a_daily_bar() -> None:
    got = choose_prev_close(None, _regular(95.0, D0))
    assert got == PrevClose(Decimal("95.0"), D0, KRX_REGULAR)


@pytest.mark.parametrize("close", [None, 0.0])
def test_daily_bar_without_a_close_counts_as_missing(close: float | None) -> None:
    assert choose_prev_close(_daily(close), None) is None
    got = choose_prev_close(_daily(close), _regular(90.0, D0))
    assert got is not None
    assert got.source == KRX_REGULAR


def test_zero_regular_close_falls_back_to_the_daily_close() -> None:
    got = choose_prev_close(_daily(100.0), _regular(0.0))
    assert got == PrevClose(Decimal("100.0"), D1, DAILY_FALLBACK)


def test_prev_close_is_immutable() -> None:
    prev = PrevClose(Decimal("1"), D1, KRX_REGULAR)
    with pytest.raises(dataclasses.FrozenInstanceError):
        prev.price = Decimal("2")  # type: ignore[misc]


# --- generate_no_chase_confirmation ----------------------------------------


class _Broker:
    def __init__(self, quote: Quote) -> None:
        self._quote = quote

    def get_quote(self, ticker: str) -> Quote:
        return self._quote


def _last(price: str) -> _Broker:
    p = Decimal(price)
    return _Broker(Quote(ticker="005930", bid=p, ask=p, last_price=p))


class _DB:
    """Serves a daily bar dated `end` and a regular close dated the day before `before`."""

    def __init__(
        self,
        daily: float | None = 70000.0,
        regular: float | None = 70000.0,
        *,
        daily_error: Exception | None = None,
        regular_error: Exception | None = None,
    ) -> None:
        self._daily = daily
        self._regular = regular
        self._daily_error = daily_error
        self._regular_error = regular_error
        self.daily_calls = 0
        self.regular_calls = 0

    def get_adjusted_daily_bars(self, ticker, *, start, end):  # noqa: ANN001, ANN201
        self.daily_calls += 1
        if self._daily_error is not None:
            raise self._daily_error
        if self._daily is None:
            return []
        return [AdjustedDailyBar(code=ticker.value, date=end, close=self._daily, source="kiwoom")]

    def get_regular_session_close(self, ticker, *, before, lookback_days):  # noqa: ANN001, ANN201
        self.regular_calls += 1
        if self._regular_error is not None:
            raise self._regular_error
        if self._regular is None:
            return None
        return RegularSessionClose(
            code=ticker.value, date=before - dt.timedelta(days=1), close=self._regular
        )


class _RecordingLogger:
    def __init__(self) -> None:
        self.records: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):  # noqa: ANN204
        def log(event: str, **kw: object) -> None:
            self.records.append((level, event, kw))

        return log


def test_move_exactly_at_the_cap_still_confirms() -> None:
    """72,100 / 70,000 - 1 = 3.0% exactly: the cap is `move > 3%`, so this enters."""
    signal = generate_no_chase_confirmation(TICKER, _last("72100"), _DB(), EXPIRES)
    assert signal is not None
    assert Decimal(signal.metadata["pre_entry_move"]) == MAX_PRE_ENTRY_MOVE


def test_one_won_above_the_cap_is_refused() -> None:
    assert generate_no_chase_confirmation(TICKER, _last("72101"), _DB(), EXPIRES) is None


def test_confirmation_signal_shape() -> None:
    signal = generate_no_chase_confirmation(TICKER, _last("70700"), _DB(), EXPIRES)
    assert signal is not None
    assert signal.direction == SignalDirection.BUY
    assert signal.source == SignalSource.TECHNICAL
    assert signal.confidence.value == 0.5
    assert signal.ticker == TICKER
    md = signal.metadata
    assert md["source_type"] == "no_chase_entry_filter"
    assert md["prev_close_source"] == KRX_REGULAR
    assert md["current_price"] == "70700"
    assert md["max_pre_entry_move"] == "0.03"
    assert Decimal(md["pre_entry_move"]) == Decimal("0.01")


def test_last_price_takes_precedence_over_the_book_mid() -> None:
    quote = Quote(
        ticker="005930", bid=Decimal("80000"), ask=Decimal("80100"), last_price=Decimal("70000")
    )
    signal = generate_no_chase_confirmation(TICKER, _Broker(quote), _DB(), EXPIRES)
    assert signal is not None
    assert signal.metadata["current_price"] == "70000"


def test_empty_book_without_last_price_refuses_before_any_db_read() -> None:
    db = _DB()
    quote = Quote(ticker="005930", bid=Decimal("0"), ask=Decimal("0"))
    assert generate_no_chase_confirmation(TICKER, _Broker(quote), db, EXPIRES) is None
    assert (db.daily_calls, db.regular_calls) == (0, 0)


def test_no_daily_and_no_regular_close_refuses() -> None:
    assert generate_no_chase_confirmation(TICKER, _last("70000"), _DB(None, None), EXPIRES) is None


def test_regular_only_without_daily_bar_still_confirms() -> None:
    signal = generate_no_chase_confirmation(TICKER, _last("70000"), _DB(None, 70000.0), EXPIRES)
    assert signal is not None
    assert signal.metadata["prev_close_source"] == KRX_REGULAR


def test_regular_db_error_with_no_daily_bar_refuses_and_logs_the_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    log = _RecordingLogger()
    monkeypatch.setattr(entry_filter, "logger", log)
    db = _DB(None, regular_error=DatabaseError(message="connection refused"))
    assert generate_no_chase_confirmation(TICKER, _last("70000"), db, EXPIRES) is None
    [(level, _event, kw)] = [r for r in log.records if "no prior daily close" in r[1]]
    assert level == "warning"
    assert "connection refused" in kw["regular_error"]


def test_daily_bar_db_error_propagates() -> None:
    """Only the slow minute-bar read is guarded; a failing daily read is not swallowed."""
    db = _DB(daily_error=DatabaseError(message="daily_bars_adjusted unavailable"))
    with pytest.raises(DatabaseError, match="daily_bars_adjusted unavailable"):
        generate_no_chase_confirmation(TICKER, _last("70000"), db, EXPIRES)


def test_non_database_error_from_regular_read_propagates() -> None:
    db = _DB(regular_error=TimeoutError("socket timeout"))
    with pytest.raises(TimeoutError):
        generate_no_chase_confirmation(TICKER, _last("70000"), db, EXPIRES)
