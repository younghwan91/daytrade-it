"""BacktestHandler reads post-2026-09-14 daily bars through the regular session.

From ``AFTERMARKET_FROM`` the high/low/close/volume of ``daily_bars_adjusted`` include KRX
after-market trades. ``patch_regular_session`` rebuilds those rows from regular-session
minute-bar aggregates and drops rows that have none (``regular_daily`` semantics).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from daytrade_it.application.handlers.backtest import (
    BacktestCommand,
    BacktestHandler,
    patch_regular_session,
)
from daytrade_it.domain.services.krx_session import AFTERMARKET_FROM
from daytrade_it.infrastructure.brokers.base import KST
from daytrade_it.infrastructure.external.quant_airflow_db_client import (
    AdjustedDailyBar,
    RegularSessionDailyBar,
)


def _daily(day: dt.date, close: float, volume: int = 0, code: str = "005930") -> AdjustedDailyBar:
    return AdjustedDailyBar(
        code=code,
        date=day,
        open=close - 50,
        high=close + 100,
        low=close - 100,
        close=close,
        volume=volume,
        trade_value=999,
        source="kiwoom",
    )


def _regular(
    day: dt.date, close: float | None, volume: int = 0, code: str = "005930"
) -> RegularSessionDailyBar:
    return RegularSessionDailyBar(
        code=code,
        date=day,
        high=None if close is None else close + 10,
        low=None if close is None else close - 10,
        close=close,
        volume=volume,
        trade_value=7,
    )


PRE = AFTERMARKET_FROM - dt.timedelta(days=3)  # 2026-09-11 (Fri)
POST = AFTERMARKET_FROM  # 2026-09-14 (Mon), first contaminated session


# -- patch_regular_session ---------------------------------------------------------------


def test_pre_cutoff_row_is_unchanged_even_with_an_aggregate() -> None:
    bar = _daily(PRE, 10_000, volume=5)

    [out] = patch_regular_session([bar], [_regular(PRE, 9_000, volume=1)])

    assert out == bar


def test_post_cutoff_row_takes_the_regular_session_values_and_keeps_its_open() -> None:
    bar = _daily(POST, 10_000, volume=2_000_000)

    [out] = patch_regular_session([bar], [_regular(POST, 9_900, volume=300)])

    assert (out.high, out.low, out.close) == (9_910.0, 9_890.0, 9_900.0)
    assert (out.volume, out.trade_value) == (300, 7)
    assert out.open == bar.open == 9_950.0
    assert (out.code, out.date, out.source) == (bar.code, bar.date, bar.source)
    assert bar.close == 10_000  # input not mutated


@pytest.mark.parametrize(
    "regular",
    [
        [],
        [_regular(POST + dt.timedelta(days=1), 9_900)],  # another session
        [_regular(POST, 9_900, code="000660")],  # another ticker
        [_regular(POST, None)],  # aggregate without a close
    ],
)
def test_post_cutoff_row_without_an_aggregate_is_dropped(
    regular: list[RegularSessionDailyBar],
) -> None:
    assert patch_regular_session([_daily(POST, 10_000)], regular) == []


def test_mixed_rows_keep_order_and_drop_only_the_unmatched_contaminated_one() -> None:
    later = POST + dt.timedelta(days=1)
    bars = [_daily(PRE, 10_000), _daily(POST, 10_000), _daily(later, 10_500)]

    out = patch_regular_session(bars, [_regular(later, 10_200)])

    assert [b.date for b in out] == [PRE, later]
    assert out[0] == bars[0]
    assert out[1].close == 10_200


def test_empty_inputs() -> None:
    assert patch_regular_session([], []) == []
    assert patch_regular_session([], [_regular(POST, 9_900)]) == []
    pre = [_daily(PRE, 10_000)]
    assert patch_regular_session(pre, []) == pre


# -- handler -----------------------------------------------------------------------------


def _bar(day: int, close: float, volume: int = 0) -> AdjustedDailyBar:
    return AdjustedDailyBar(
        code="005930",
        date=dt.date(2026, 9, day),
        open=close,
        high=close,
        low=close,
        close=close,
        volume=volume,
        source="test",
    )


def _session(day: int, close: float, volume: int = 0) -> RegularSessionDailyBar:
    return RegularSessionDailyBar(
        code="005930",
        date=dt.date(2026, 9, day),
        high=close,
        low=close,
        close=close,
        volume=volume,
    )


class _FakeMarketData:
    def __init__(
        self, bars: list[AdjustedDailyBar], regular: list[RegularSessionDailyBar] | None
    ) -> None:
        self._bars = bars
        self._regular = regular
        self.regular_calls: list[tuple[str, dt.date, dt.date]] = []

    def get_adjusted_daily_bars(self, ticker, *, start, end):  # noqa: ANN001, ANN201
        return self._bars

    def get_regular_session_daily_bars(self, ticker, *, start, end):  # noqa: ANN001, ANN201
        self.regular_calls.append((ticker.value, start, end))
        if self._regular is None:
            raise AssertionError("no contaminated rows: minute bars must not be read")
        return [r for r in self._regular if start <= r.date <= end]


def _command() -> BacktestCommand:
    return BacktestCommand(
        tickers=["005930"],
        start_date=dt.datetime(2026, 9, 1, tzinfo=dt.UTC),
        end_date=dt.datetime(2026, 9, 30, tzinfo=dt.UTC),
        initial_capital=Decimal("10000000"),
        strategy="news_momentum",
    )


async def test_handler_trades_on_regular_session_closes_after_the_cutoff() -> None:
    # Daily closes (after-market included) never trade through either limit, so on the raw
    # rows there is no trade at all; the regular-session closes fill both legs.
    bars = [
        _bar(11, 10_000, volume=2_000_000),  # pre-cutoff: high volume -> BUY, limit 10,000
        _bar(14, 10_000, volume=2_000_000),  # daily touches 10,000 | regular 9,900 -> bought
        _bar(15, 10_000),  # daily flat | regular 10,600 (+6%) -> SELL, limit 10,600
        _bar(16, 10_700),  # no minute bars -> dropped (would have sold here)
        _bar(17, 10_000),  # daily below the limit | regular 10,700 -> sold at 10,600
    ]
    regular = [_session(14, 9_900, volume=100), _session(15, 10_600), _session(17, 10_700)]
    market = _FakeMarketData(bars, regular)
    handler = BacktestHandler(market_data_client=market)  # type: ignore[arg-type]

    result = await handler.handle(_command())

    assert market.regular_calls == [("005930", AFTERMARKET_FROM, dt.date(2026, 9, 30))]
    [trade] = result.trades
    assert trade.entry_price == Decimal("10000")
    assert trade.exit_price == Decimal("10600")
    assert trade.entry_date == dt.datetime(2026, 9, 14, 15, 30, tzinfo=KST)
    assert trade.exit_date == dt.datetime(2026, 9, 17, 15, 30, tzinfo=KST)
    assert [p["date"][:10] for p in result.equity_curve] == [
        "2026-09-11",
        "2026-09-14",
        "2026-09-15",
        "2026-09-17",
    ]


async def test_handler_does_not_read_minute_bars_for_pre_cutoff_ranges() -> None:
    bars = [_bar(1, 10_000), _bar(2, 10_100)]
    market = _FakeMarketData(bars, regular=None)
    handler = BacktestHandler(market_data_client=market)  # type: ignore[arg-type]

    result = await handler.handle(_command())

    assert market.regular_calls == []
    assert [p["date"][:10] for p in result.equity_curve] == ["2026-09-01", "2026-09-02"]
