"""AutoTrader: 1-share entries through execute_trade, flat by the close."""

import datetime as dt
import json
import sys
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

from daytrade_it.application.trading import auto_trader
from daytrade_it.application.trading.auto_trader import (
    AutoTrader,
    TradingLimits,
    limits_from_strings,
    limits_to_strings,
    rank_batch,
)
from daytrade_it.domain.entities.signal import SignalDirection, SignalSource, TradingSignal
from daytrade_it.domain.value_objects import Confidence, Ticker
from daytrade_it.infrastructure.brokers.base import (
    KST,
    Account,
    MinuteBar,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderStatusEnum,
    OrderType,
    Position,
    Quote,
)
from daytrade_it.shared.errors import BrokerError, OrderNotFoundError, OrderRejectedError
from daytrade_it.shared.jsonl import read_jsonl

_REAL_DISCLOSURE_BLOCKS = auto_trader._disclosure_blocks  # the fixture below stubs it


class Clock:
    def __init__(self, hhmm: str) -> None:
        h, m = map(int, hhmm.split(":"))
        self.now = dt.datetime(2026, 9, 14, h, m, tzinfo=KST)

    def __call__(self) -> dt.datetime:
        return self.now

    def advance(self, **kw: int) -> None:
        self.now += dt.timedelta(**kw)


@dataclass
class FakeBroker:
    bid: str = "70000"
    ask: str = "70100"
    positions_exclusive: bool = False  # True: an in-process paper book

    def __post_init__(self) -> None:
        self.positions: dict[str, int] = {}
        self.orders: list = []
        self.unfilled: dict[str, OrderStatus] = {}
        self.filled: dict[str, OrderStatus] = {}
        self.cancelled: list[str] = []
        self.place_error: Exception | None = None
        self._seq = 0
        self.bars: dict[str, list[MinuteBar]] | None = None  # None: no chart feed
        self.bar_calls = 0

    def get_minute_bars(self, ticker: str, day: dt.date | None = None) -> list[MinuteBar]:
        self.bar_calls += 1
        if self.bars is None:
            raise NotImplementedError
        return self.bars.get(ticker, [])

    def get_account(self) -> Account:
        return Account(
            account_id="a",
            cash=Decimal("10000000"),
            buying_power=Decimal("10000000"),
            equity=Decimal("10000000"),
        )

    def get_positions(self) -> list[Position]:
        return [
            Position(ticker=t, quantity=Decimal(q), average_price=Decimal("70000"))
            for t, q in self.positions.items()
            if q > 0
        ]

    def get_quote(self, ticker: str) -> Quote:
        return Quote(ticker=ticker, bid=Decimal(self.bid), ask=Decimal(self.ask))

    def place_order(self, order) -> OrderResult:  # noqa: ANN001
        if self.place_error:
            raise self.place_error
        self._seq += 1
        order_id = f"{self._seq:07d}"
        self.orders.append(order)
        self.unfilled[order_id] = OrderStatus(
            order_id=order_id,
            status=OrderStatusEnum.SUBMITTED,
            filled_quantity=Decimal(0),
            remaining_quantity=order.quantity,
        )
        return OrderResult(
            order_id=order_id,
            client_order_id=None,
            ticker=order.ticker,
            quantity=order.quantity,
            filled_quantity=Decimal(0),
            side=order.side,
            order_type=order.order_type,
            status=OrderStatusEnum.SUBMITTED,
        )

    def fill(self, order_id: str, ticker: str, price: str | None = None) -> None:
        """Fill one share. With `price`, the status stays readable like the paper
        broker's (FILLED + filled_avg_price); without it the order vanishes like
        Kiwoom's unfilled list."""
        status = self.unfilled.pop(order_id)
        delta = 1
        for o in reversed(self.orders):  # the latest order on the ticker decides the side
            if o.ticker == ticker:
                delta = -int(status.remaining_quantity) if o.side == OrderSide.SELL else 1
                break
        self.positions[ticker] = self.positions.get(ticker, 0) + delta
        if price is not None:
            self.filled[order_id] = OrderStatus(
                order_id=order_id,
                status=OrderStatusEnum.FILLED,
                filled_quantity=status.remaining_quantity,
                remaining_quantity=Decimal(0),
                filled_avg_price=Decimal(price),
            )

    def get_order_status(self, order_id: str) -> OrderStatus:
        if order_id in self.filled:
            return self.filled[order_id]
        if order_id not in self.unfilled:
            raise OrderNotFoundError(f"Order not found: {order_id}", broker_name="fake")
        return self.unfilled[order_id]

    def cancel_order(self, order_id: str) -> bool:
        self.cancelled.append(order_id)
        return self.unfilled.pop(order_id, None) is not None


def _signal(
    ticker: str = "005930", direction: SignalDirection = SignalDirection.BUY
) -> TradingSignal:
    return TradingSignal(
        ticker=Ticker(value=ticker),
        direction=direction,
        confidence=Confidence(value=0.8),
        source=SignalSource.COMPOSITE,
        expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=2),
    )


@pytest.fixture(autouse=True)
def _no_kill_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from daytrade_it.interfaces.mcp import tools

    monkeypatch.setattr(tools, "_KILL_SWITCH_PATH", tmp_path / "no_such_live_STOP")
    from daytrade_it.application.trading import auto_trader

    monkeypatch.setattr(auto_trader, "_disclosure_blocks", lambda _ticker: False)


def _trader(
    tmp_path: Path,
    broker: FakeBroker,
    clock: Clock,
    *,
    live: bool = True,
    limits: TradingLimits | None = None,
) -> AutoTrader:
    if limits is None:
        return AutoTrader(broker, tmp_path / "ledger", live=live, clock=clock)
    return AutoTrader(broker, tmp_path / "ledger", live=live, clock=clock, limits=limits)


def _rows(tmp_path: Path) -> list[dict]:
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    return [json.loads(line) for line in path.open(encoding="utf-8")] if path.exists() else []


def _events(tmp_path: Path) -> list[str]:
    return [r["event"] for r in _rows(tmp_path)]


async def test_live_entry_is_one_share_limit_at_ask(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal())
    assert len(broker.orders) == 1
    order = broker.orders[0]
    assert (order.side, order.order_type, order.quantity) == (OrderSide.BUY, OrderType.LIMIT, 1)
    assert order.limit_price == Decimal("70100")
    assert _events(tmp_path) == ["baseline", "entry_submitted"]


async def test_dry_run_places_nothing(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    await _trader(tmp_path, broker, clock, live=False).enter(_signal())
    assert broker.orders == []
    assert "entry_dry_run" in _events(tmp_path)


@pytest.mark.parametrize("hhmm", ["08:59", "14:30", "15:00"])
async def test_no_entries_outside_window(tmp_path: Path, hhmm: str) -> None:
    broker = FakeBroker()
    await _trader(tmp_path, broker, Clock(hhmm)).enter(_signal())
    assert broker.orders == []


async def test_sell_signals_never_enter(tmp_path: Path) -> None:
    broker = FakeBroker()
    await _trader(tmp_path, broker, Clock("10:00")).enter(_signal(direction=SignalDirection.SELL))
    assert broker.orders == []


async def test_one_entry_per_ticker_per_day(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    await trader.enter(_signal())
    assert len(broker.orders) == 1


async def test_never_buys_a_ticker_the_user_already_holds(tmp_path: Path) -> None:
    broker = FakeBroker()
    broker.positions["005930"] = 10
    await _trader(tmp_path, broker, Clock("10:00")).enter(_signal())
    assert broker.orders == []


async def test_no_ask_or_over_notional_cap_is_skipped(tmp_path: Path) -> None:
    limit_up = FakeBroker(bid="91000", ask="0")
    await _trader(tmp_path, limit_up, Clock("10:00")).enter(_signal())
    assert limit_up.orders == []

    pricey = FakeBroker(bid="500000", ask="500500")
    await _trader(tmp_path / "b", pricey, Clock("10:00")).enter(_signal())
    assert pricey.orders == []


async def test_concurrent_cap_counts_pending_and_held(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = AutoTrader(
        broker,
        tmp_path / "ledger",
        live=True,
        clock=clock,
        limits=TradingLimits(max_open_positions=2),
    )
    for t in ("005930", "000660", "035420"):
        await trader.enter(_signal(t))
    assert [o.ticker for o in broker.orders] == ["005930", "000660"]


async def test_refusal_and_broker_error_do_not_raise(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    broker.place_error = OrderRejectedError(message="잔고부족", broker_name="fake", symbol="005930")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    assert _events(tmp_path)[-1] == "entry_unknown"
    broker.place_error = None
    await trader.enter(_signal())  # same ticker: never retried after an unknown outcome
    assert broker.orders == []


class ReadFailsInExecuteTrade(FakeBroker):
    """`FakeBroker` whose `fail_method` raises when called from inside `execute_trade`
    (after `ok_calls` successful calls there), so AutoTrader's own reads still succeed."""

    def __init__(self, fail_method: str, ok_calls: int = 0) -> None:
        super().__init__()
        self.fail_method: str | None = fail_method
        self._ok_left = ok_calls

    def _maybe_fail(self, method: str) -> None:
        if method != self.fail_method or not _called_from("execute_trade"):
            return
        if self._ok_left > 0:
            self._ok_left -= 1
            return
        raise ConnectionError(f"{method}: kiwoom read timed out")

    def get_quote(self, ticker: str) -> Quote:
        self._maybe_fail("get_quote")
        return super().get_quote(ticker)

    def get_account(self) -> Account:
        self._maybe_fail("get_account")
        return super().get_account()

    def get_positions(self) -> list[Position]:
        self._maybe_fail("get_positions")
        return super().get_positions()


def _called_from(func_name: str) -> bool:
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_code.co_name == func_name:
            return True
        frame = frame.f_back
    return False


async def test_entry_read_failed_scenario(tmp_path: Path) -> None:
    """Ledger-schema scenario: one pre-order read failure writes `entry_read_failed`."""
    broker, clock = ReadFailsInExecuteTrade("get_quote"), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal())
    assert broker.orders == []
    assert _events(tmp_path) == ["baseline", "entry_read_failed"]


@pytest.mark.parametrize(
    ("method", "ok_calls", "read"),
    [
        ("get_quote", 0, "quote"),
        ("get_positions", 0, "holdings"),
        ("get_account", 0, "account"),
        ("get_positions", 1, "positions"),
    ],
)
async def test_pre_order_read_failure_is_not_entry_unknown_and_ticker_stays_open(
    tmp_path: Path, method: str, ok_calls: int, read: str
) -> None:
    """#21 (A-11): a failed broker read inside `execute_trade` sent no order. It is
    recorded as `entry_read_failed` (not `entry_unknown`), the ticker is not marked
    entered and uses no daily slot, and a later signal for it enters normally."""
    broker, clock = ReadFailsInExecuteTrade(method, ok_calls), Clock("10:00")
    trader = _trader(tmp_path, broker, clock, limits=TradingLimits(max_entries_per_day=1))
    await trader.enter(_signal())

    assert broker.orders == []
    row = _rows(tmp_path)[-1]
    assert row["event"] == "entry_read_failed"
    assert f"Could not read {read} before ordering" in row["error"]
    assert "entry_unknown" not in _events(tmp_path)

    broker.fail_method = None  # the broker recovers; a later news signal arrives
    clock.advance(minutes=1)
    await trader.enter(_signal())
    assert len(broker.orders) == 1
    assert _events(tmp_path)[-1] == "entry_submitted"


async def test_pre_order_read_failure_survives_a_restart_without_blocking(tmp_path: Path) -> None:
    """Replaying the ledger on restart does not turn `entry_read_failed` into an entry."""
    broker, clock = ReadFailsInExecuteTrade("get_quote"), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal())
    broker.fail_method = None

    restarted = _trader(tmp_path, broker, clock)
    await restarted.enter(_signal())
    assert len(broker.orders) == 1


async def test_failure_after_submission_is_still_entry_unknown(tmp_path: Path) -> None:
    """The order went out and the response was lost: `entry_unknown`, never retried."""

    class LostResponse(FakeBroker):
        def place_order(self, order) -> OrderResult:  # noqa: ANN001
            super().place_order(order)
            raise ConnectionError("response lost after send")

    broker, clock = LostResponse(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    assert len(broker.orders) == 1
    assert _events(tmp_path)[-1] == "entry_unknown"

    clock.advance(minutes=1)
    await trader.enter(_signal())
    assert len(broker.orders) == 1  # same ticker blocked for the day


async def test_stale_entry_order_is_cancelled_after_ttl(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    trader.manage()
    assert broker.cancelled == []
    clock.advance(minutes=5)
    trader.manage()
    assert broker.cancelled == ["0000001"]


async def test_flatten_sells_only_the_traders_share(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    broker.positions["000660"] = 7  # user's own, untouched
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))
    broker.fill("0000001", "005930")

    clock.now = clock.now.replace(hour=15, minute=10)
    trader.manage()

    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert [(o.ticker, o.quantity, o.order_type, o.limit_price) for o in sells] == [
        ("005930", 1, OrderType.LIMIT, Decimal("70000"))
    ]


async def test_flatten_never_sells_user_shares_of_an_unfilled_entry(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))
    clock.advance(minutes=5)
    trader.manage()  # cancelled with zero fill
    broker.positions["005930"] = 3  # user buys by hand later

    clock.now = clock.now.replace(hour=15, minute=10)
    trader.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []


async def test_exit_retries_after_delay_and_not_every_tick(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=10)
    trader.manage()
    clock.advance(seconds=30)
    trader.manage()
    assert sum(o.side == OrderSide.SELL for o in broker.orders) == 1
    clock.advance(minutes=3)
    trader.manage()  # still held: cancel the stale exit, resend at the bid
    assert sum(o.side == OrderSide.SELL for o in broker.orders) == 2
    assert "0000002" in broker.cancelled


async def test_restart_resumes_from_ledger(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal("005930"))
    broker.fill("0000001", "005930")

    restarted = _trader(tmp_path, broker, clock)
    await restarted.enter(_signal("005930"))
    assert len(broker.orders) == 1  # no re-entry after restart

    clock.now = clock.now.replace(hour=15, minute=10)
    restarted.manage()
    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert len(sells) == 1  # baseline kept from ledger, not re-snapshotted with the bot's share


class _LogRecorder:
    """Stands in for `auto_trader.logger`: records (level, event, fields)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):
        def log(event: str, *args: object, **kw: object) -> None:
            self.calls.append((level, event, kw))

        return log

    def errors(self, prefix: str) -> list[dict]:
        return [kw for lvl, ev, kw in self.calls if lvl == "error" and ev.startswith(prefix)]


@pytest.fixture
def log(monkeypatch: pytest.MonkeyPatch) -> _LogRecorder:
    rec = _LogRecorder()
    monkeypatch.setattr(auto_trader, "logger", rec)
    return rec


_UNTRACKED = "auto_trader: LEDGER DAMAGED -- held above baseline with no restored entry"
_SUSPENDED = "auto_trader: LEDGER DAMAGED -- exits suspended on a shared account"


@pytest.mark.parametrize(
    "bad_line",
    [
        '{"ts": "2026-09-14T09:59:00+09:00", "event": "entry_subm\n',  # cut mid-write
        '{"ts": "2026-09-14T09:59:00+09:00", "event": "entry_submitted"}\n',  # no ticker
    ],
)
@pytest.mark.parametrize("exclusive", [False, True])
async def test_damaged_ledger_restores_around_the_bad_line_and_buys_nothing_new(
    tmp_path: Path, bad_line: str, exclusive: bool, log: _LogRecorder
) -> None:
    """#19: the lost line may have been an order -- restore the rest, buy nothing new.

    Exits run only on an exclusive (paper) book; on the shared live account a lost exit
    or fill row could make the trader sell another program's share (A-02), so nothing
    is sold and the position is reported instead.
    """
    broker, clock = FakeBroker(positions_exclusive=exclusive), Clock("10:00")
    broker.positions["000660"] = 7  # user's own, in the baseline row
    await _trader(tmp_path, broker, clock).enter(_signal("005930"))
    broker.fill("0000001", "005930")
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    baseline_row, entry_row = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text(baseline_row + bad_line + entry_row, encoding="utf-8")

    restarted = _trader(tmp_path, broker, clock)
    await restarted.enter(_signal("035420"))
    assert len(broker.orders) == 1  # no new entry on a damaged ledger
    assert restarted._state.unreadable_lines == [2]
    assert "005930" in restarted._state.entries  # the row after the bad line was restored

    clock.now = clock.now.replace(hour=15, minute=10)
    restarted.manage()
    sells = [(o.ticker, o.quantity) for o in broker.orders if o.side == OrderSide.SELL]
    if exclusive:
        assert sells == [("005930", 1)]
        assert read_jsonl(path).rows[-1]["event"] == "exit_submitted"
        assert log.errors(_SUSPENDED) == []
    else:
        assert sells == []
        assert [e["positions"] for e in log.errors(_SUSPENDED)] == [{"005930": 1}]
        assert restarted.report_leftovers() == {"005930": 1}
        assert read_jsonl(path).rows[-1]["event"] == "overnight_positions"
    assert log.errors(_UNTRACKED) == []  # 000660 is the user's baseline, not untracked


async def test_restart_after_truncated_last_line_appends_readable_rows(tmp_path: Path) -> None:
    """#19: a crash mid-write must not glue the next row onto the broken one."""
    broker, clock = FakeBroker(positions_exclusive=True), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal("005930"))
    broker.fill("0000001", "005930")
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write('{"ts": "2026-09-14T10:01:00+09:00", "event": "ent')  # no newline

    restarted = _trader(tmp_path, broker, clock)
    clock.now = clock.now.replace(hour=15, minute=10)
    restarted.manage()
    assert [(o.ticker, o.side) for o in broker.orders][-1] == ("005930", OrderSide.SELL)

    read = read_jsonl(path)
    assert read.bad_lines == [3]
    assert read.rows[-1]["event"] == "exit_submitted"

    again = _trader(tmp_path, broker, clock)
    clock.now = clock.now.replace(hour=10, minute=30)  # inside the entry window
    await again.enter(_signal("035420"))  # same damaged day: still no new entries
    assert sum(o.side == OrderSide.BUY for o in broker.orders) == 1


@pytest.mark.parametrize("exclusive", [False, True])
async def test_lost_entry_that_fills_later_is_reported_never_traded(
    tmp_path: Path, exclusive: bool, log: _LogRecorder
) -> None:
    """#19 review: a lost ``entry_submitted`` row leaves its order outside every open-order
    list (no TTL cancel) and outside ``entries`` (never sold). Holdings above baseline that
    no restored entry explains are logged at ERROR, throttled, and at shutdown."""
    broker, clock = FakeBroker(positions_exclusive=exclusive), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal("005930"))
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    baseline_row, _entry_row = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text(
        baseline_row + '{"ts": "2026-09-14T10:00:00+09:00", "event": "entry_s\n', encoding="utf-8"
    )
    broker.fill("0000001", "005930")  # the order the ledger lost fills later

    restarted = _trader(tmp_path, broker, clock)
    restarted.manage()
    clock.advance(minutes=1)
    restarted.manage()  # throttled
    clock.advance(minutes=5)
    restarted.manage()
    assert [e["positions"] for e in log.errors(_UNTRACKED)] == [{"005930": 1}, {"005930": 1}]

    clock.now = clock.now.replace(hour=15, minute=10)
    restarted.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []
    assert broker.cancelled == []  # unknown to the ledger: never cancelled blind either

    log.calls.clear()
    assert restarted.report_leftovers() == {}  # nothing restored as ours
    assert [e["positions"] for e in log.errors(_UNTRACKED)] == [{"005930": 1}]


async def test_exit_is_not_blocked_by_kill_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from daytrade_it.interfaces.mcp import tools

    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")

    kill = tmp_path / "live_STOP"
    kill.write_text("stop", encoding="utf-8")
    monkeypatch.setattr(tools, "_KILL_SWITCH_PATH", kill)
    clock.now = clock.now.replace(hour=15, minute=10)
    trader.manage()
    assert any(o.side == OrderSide.SELL for o in broker.orders)


async def test_entry_needs_deposit_cash_not_margin(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    low_cash = Account(
        account_id="a",
        cash=Decimal("50000"),  # deposit: less than one 70,100 share
        buying_power=Decimal("13000000"),  # margin-inflated orderable amount
        equity=Decimal("50000"),
    )
    broker.get_account = lambda: low_cash  # type: ignore[method-assign]
    await _trader(tmp_path, broker, clock).enter(_signal())
    assert broker.orders == []


async def test_cash_check_counts_todays_open_entries(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    cash = Account(
        account_id="a",
        cash=Decimal("120000"),
        buying_power=Decimal("120000"),
        equity=Decimal("120000"),
    )
    broker.get_account = lambda: cash  # type: ignore[method-assign]
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))  # 70,100 committed
    await trader.enter(_signal("000660"))  # 120,000 - 70,100 < 70,801 -> refused
    assert [o.ticker for o in broker.orders] == ["005930"]


async def test_cash_check_releases_an_entry_cancelled_unfilled(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    cash = Account(
        account_id="a",
        cash=Decimal("120000"),
        buying_power=Decimal("120000"),
        equity=Decimal("120000"),
    )
    broker.get_account = lambda: cash  # type: ignore[method-assign]
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))
    clock.advance(minutes=6)
    trader.manage()  # past the TTL: cancelled with nothing bought
    await trader.enter(_signal("000660"))
    assert [o.ticker for o in broker.orders] == ["005930", "000660"]


async def test_flatten_starts_at_1500_and_retries_every_minute_with_deeper_limits(
    tmp_path: Path,
) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")

    clock.now = clock.now.replace(hour=14, minute=59)
    trader.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []

    clock.now = clock.now.replace(hour=15, minute=0)
    for _ in range(6):  # still held every time: each minute resends lower
        trader.manage()
        clock.advance(minutes=1)
    limits = [o.limit_price for o in broker.orders if o.side == OrderSide.SELL]
    assert limits == [
        Decimal("70000"),
        Decimal("70000") * Decimal("0.995"),
        Decimal("70000") * Decimal("0.990"),
        Decimal("70000") * Decimal("0.985"),
        Decimal("70000") * Decimal("0.980"),
        Decimal("70000") * Decimal("0.980"),  # capped at 2% below bid
    ]


async def test_leftover_position_at_shutdown_is_recorded(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=30)
    assert trader.report_leftovers() == {"005930": 1}
    assert _events(tmp_path)[-1] == "overnight_positions"


async def test_no_leftover_report_when_flat(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    clock.advance(minutes=5)
    trader.manage()  # entry cancelled unfilled
    clock.now = clock.now.replace(hour=15, minute=30)
    assert trader.report_leftovers() == {}
    assert "overnight_positions" not in _events(tmp_path)


def _bars(*spec: tuple[str, int, int]) -> list[MinuteBar]:
    """(HH:MM, close, volume) -> bars on the Clock's day, tz-naive like Kiwoom."""
    out = []
    for hhmm, close, vol in spec:
        h, m = map(int, hhmm.split(":"))
        c = Decimal(close)
        out.append(MinuteBar(dt.datetime(2026, 9, 14, h, m), c, c, c, c, vol))
    return out


async def _held_from_0901(
    tmp_path: Path, broker: FakeBroker, limits: TradingLimits | None = None
) -> tuple[AutoTrader, Clock]:
    clock = Clock("09:01")
    trader = _trader(tmp_path, broker, clock, limits=limits)
    await trader.enter(_signal("005930"))  # limit at ask 70100
    broker.fill("0000001", "005930")
    return trader, clock


# 진입 70100. 73000에서 거래가 몰려 VWAP≈73000, 이후 71600: 진입 대비 +2.1%, VWAP 대비 -1.9%.
_UP_THEN_BREAK = ("09:01", 73000, 10000), ("09:05", 73000, 10000), ("09:11", 71600, 100)


async def test_vwap_break_after_gain_sells_before_the_close(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    broker.bars = {"005930": _bars(*_UP_THEN_BREAK)}
    clock.now = clock.now.replace(minute=12)
    trader.manage()
    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert [(o.ticker, o.quantity, o.limit_price) for o in sells] == [
        ("005930", 1, Decimal("70000"))
    ]
    assert "exit_signal" in _events(tmp_path)


async def test_no_vwap_exit_when_gain_below_minimum(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    # +1.3% only: below VWAP but the position never reached +2%.
    broker.bars = {"005930": _bars(("09:01", 73000, 10000), ("09:11", 71000, 100))}
    clock.now = clock.now.replace(minute=12)
    trader.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []


async def test_vwap_exit_ignores_the_forming_minute(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    broker.bars = {"005930": _bars(*_UP_THEN_BREAK)}
    clock.now = clock.now.replace(minute=11, second=30)  # 09:11 bar still forming
    trader.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []
    clock.advance(seconds=60)  # 09:12:30, 09:11 closed, check interval passed
    trader.manage()
    assert len([o for o in broker.orders if o.side == OrderSide.SELL]) == 1


async def test_vwap_check_is_rate_limited_per_ticker(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    broker.bars = {"005930": _bars(("09:01", 73000, 10000))}
    clock.now = clock.now.replace(minute=12)
    trader.manage()
    clock.advance(seconds=20)
    trader.manage()
    assert broker.bar_calls == 1


async def test_no_chart_feed_means_hold_to_flatten(tmp_path: Path) -> None:
    broker = FakeBroker()  # bars None -> NotImplementedError
    trader, clock = await _held_from_0901(tmp_path, broker)
    clock.now = clock.now.replace(minute=30)
    trader.manage()
    assert [o for o in broker.orders if o.side == OrderSide.SELL] == []


async def test_unfilled_entry_is_not_checked_for_vwap_exit(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("09:01")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))  # never filled
    broker.bars = {"005930": _bars(*_UP_THEN_BREAK)}
    clock.now = clock.now.replace(minute=3)
    trader.manage()
    assert broker.bar_calls == 0


async def test_unfilled_early_exit_is_repriced_after_retry_interval(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    broker.bars = {"005930": _bars(*_UP_THEN_BREAK)}
    clock.now = clock.now.replace(minute=12)
    trader.manage()
    clock.advance(minutes=1)
    trader.manage()
    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert [o.limit_price for o in sells] == [Decimal("70000"), Decimal("69650")]
    assert broker.cancelled[-1] == "0000002"


# -- fill ledger -------------------------------------------------------------------


def _fills(tmp_path: Path) -> list[tuple]:
    return [
        (r["role"], r["ticker"], r["order_id"], r["side"], r["quantity"], r["avg_price"])
        for r in _rows(tmp_path)
        if r["event"] == "fill"
    ]


async def test_entry_fill_is_recorded_with_broker_avg_price(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    trader.manage()
    assert _fills(tmp_path) == []
    broker.fill("0000001", "005930", price="70050")
    clock.advance(minutes=1)
    trader.manage()
    assert _fills(tmp_path) == [("entry", "005930", "0000001", "BUY", 1, "70050")]
    assert _events(tmp_path)[-1] == "entry_resolved"
    clock.advance(minutes=5)
    trader.manage()  # resolved: no TTL cancel, no second fill row
    assert broker.cancelled == []
    assert len(_fills(tmp_path)) == 1


async def test_exit_fill_is_recorded_and_polling_stops(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")  # vanished like Kiwoom: no price, no fill row
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()  # exit 0000002 submitted
    broker.fill("0000002", "005930", price="69990")
    clock.advance(minutes=1)
    trader.manage()
    assert _fills(tmp_path) == [("exit", "005930", "0000002", "SELL", 1, "69990")]
    assert [r for r in _rows(tmp_path) if r["event"] == "exit_resolved"][0]["order_id"] == (
        "0000002"
    )
    clock.advance(minutes=1)
    trader.manage()
    assert len(_fills(tmp_path)) == 1
    assert sum(o.side == OrderSide.SELL for o in broker.orders) == 1


async def test_vanished_exit_order_is_resolved_without_a_fill_row(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()
    broker.fill("0000002", "005930")  # Kiwoom: gone from the unfilled list
    clock.advance(minutes=1)
    trader.manage()
    assert _fills(tmp_path) == []
    assert "exit_resolved" in _events(tmp_path)


async def test_fill_poll_is_rate_limited_and_never_resolves_entries_on_error(
    tmp_path: Path,
) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    calls = 0
    real = broker.get_order_status

    def counting(order_id: str) -> OrderStatus:
        nonlocal calls
        calls += 1
        return real(order_id)

    broker.get_order_status = counting  # type: ignore[method-assign]
    trader.manage()
    clock.advance(seconds=20)
    trader.manage()
    assert calls == 1
    broker.fill("0000001", "005930")  # status now raises
    clock.advance(minutes=1)
    trader.manage()
    assert "entry_resolved" not in _events(tmp_path)  # TTL path still owns that call
    clock.advance(minutes=5)
    trader.manage()
    assert _events(tmp_path)[-1] == "entry_resolved"


async def test_add_on_fill_is_recorded(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    broker.fill("0000002", "005930", price="70100")
    clock.advance(minutes=1)
    trader.manage()
    assert _fills(tmp_path) == [("add_on", "005930", "0000002", "BUY", 1, "70100")]
    assert "add_on_resolved" in _events(tmp_path)


# -- finished tickers: never sell another party's share (A-02 / A-08) -------------


def _sells(broker: FakeBroker) -> list:
    return [o for o in broker.orders if o.side == OrderSide.SELL]


async def test_no_second_sell_after_own_exit_fills_and_another_party_buys(
    tmp_path: Path,
) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()  # exit 0000002
    broker.fill("0000002", "005930", price="69990")  # the trader's share is sold
    clock.advance(minutes=1)
    trader.manage()  # poll: fill + exit_resolved -> 005930 is flat
    broker.positions["005930"] = 1  # scalp-it / the user buys the same ticker
    for _ in range(5):
        clock.advance(minutes=1)
        trader.manage()
    assert len(_sells(broker)) == 1
    assert trader.report_leftovers() == {}
    assert "overnight_positions" not in _events(tmp_path)


async def test_no_second_sell_when_exit_vanishes_before_its_poll(tmp_path: Path) -> None:
    """Kiwoom: a filled exit just disappears, and the retry can come before the poll."""
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()  # exit 0000002
    clock.advance(seconds=30)
    trader.manage()  # first poll of 0000002: still resting
    broker.fill("0000002", "005930")  # filled: gone from the unfilled list, no price
    broker.positions["005930"] = 1  # another party buys
    clock.advance(seconds=30)
    trader.manage()  # retry due, poll not: the cancel is refused -> no re-sell
    assert "0000002" in broker.cancelled
    assert len(_sells(broker)) == 1
    clock.advance(seconds=30)
    trader.manage()  # the poll now sees it gone -> exit_resolved, flat
    assert "exit_resolved" in _events(tmp_path)
    for _ in range(3):
        clock.advance(minutes=1)
        trader.manage()
    assert len(_sells(broker)) == 1


async def test_refused_exit_cancel_sends_no_second_sell(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()  # exit 0000002 resting
    broker.cancel_order = lambda _order_id: False  # type: ignore[method-assign]
    for _ in range(3):
        clock.advance(minutes=1)
        trader.manage()
    assert len(_sells(broker)) == 1
    assert "exit_cancelled" not in _events(tmp_path)

    del broker.cancel_order  # the broker accepts cancels again
    clock.advance(minutes=1)
    trader.manage()
    assert len(_sells(broker)) == 2
    cancelled = [r for r in _rows(tmp_path) if r["event"] == "exit_cancelled"]
    assert [r["order_id"] for r in cancelled] == ["0000002"]
    assert "exit_resolved" not in _events(tmp_path)  # our own cancel is not "flat"


async def test_cancel_raising_sends_no_second_sell(tmp_path: Path) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()

    def boom(_order_id: str) -> bool:
        raise BrokerError("cancel down", broker_name="fake")

    broker.cancel_order = boom  # type: ignore[method-assign]
    clock.advance(minutes=1)
    trader.manage()
    assert len(_sells(broker)) == 1


def _write_ledger(tmp_path: Path, rows: list[dict]) -> None:
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"live": True, **r}) + "\n" for r in rows), encoding="utf-8")


def _ledger_ts(hhmm: str) -> str:
    return f"2026-09-14T{hhmm}:00+09:00"


async def test_restart_restores_flat_from_exit_resolved_but_not_from_exit_cancelled(
    tmp_path: Path,
) -> None:
    """A: exit resolved (done for the day). B: our cancel of a stale exit, re-sell pending."""
    ts = _ledger_ts
    rows: list[dict] = [{"ts": ts("10:00"), "event": "baseline", "positions": {}}]
    for t, oid in (("000001", "L1"), ("000002", "L2")):
        rows += [
            {
                "ts": ts("10:00"),
                "event": "entry_submitted",
                "ticker": t,
                "order_id": f"{oid}-entry",
                "limit": "70100",
                "quantity": 1,
                "signal_id": "s",
            },
            {
                "ts": ts("10:01"),
                "event": "entry_resolved",
                "ticker": t,
                "order_id": f"{oid}-entry",
                "reason": "filled",
            },
            {
                "ts": ts("15:00"),
                "event": "exit_submitted",
                "ticker": t,
                "order_id": f"{oid}-exit",
                "quantity": 1,
                "limit": "70000",
                "attempt": 0,
            },
        ]
    rows += [
        {"ts": ts("15:01"), "event": "exit_resolved", "ticker": "000001", "order_id": "L1-exit"},
        {"ts": ts("15:01"), "event": "exit_cancelled", "ticker": "000002", "order_id": "L2-exit"},
    ]
    _write_ledger(tmp_path, rows)

    broker, clock = FakeBroker(), Clock("15:05")
    broker.positions = {"000001": 1, "000002": 1}  # 000001: another party's now
    trader = _trader(tmp_path, broker, clock)
    trader._ensure_day()  # replay only: nothing sent yet

    assert trader._state.flat == {"000001"}
    assert trader._state.open_exit_orders == {}  # L1 resolved, L2 cancelled

    trader.manage()  # flatten: 000001 is flat, 000002 is re-sold

    assert [(o.ticker, o.quantity) for o in _sells(broker)] == [("000002", 1)]
    assert broker.cancelled == []  # L2-exit was already cancelled: not again
    assert trader._state.flat == {"000001"}
    assert list(trader._state.open_exit_orders) == ["0000001"]  # the re-sell


# -- status lookup errors are not "gone" -------------------------------------------


async def _exit_resting_at_1500(tmp_path: Path, broker: FakeBroker) -> tuple[AutoTrader, Clock]:
    """Entry 0000001 filled (no price, like Kiwoom); flatten sends exit 0000002."""
    clock = Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()
    assert [o.limit_price for o in _sells(broker)] == [Decimal("70000")]
    return trader, clock


async def test_transient_status_error_on_exit_does_not_mark_flat(tmp_path: Path) -> None:
    """A failed lookup (rate limit on the shared app key) is not "gone": our
    share is still sold, re-priced on the next retry."""
    broker = FakeBroker()
    trader, clock = await _exit_resting_at_1500(tmp_path, broker)
    looked_up: list[str] = []

    def rate_limited(order_id: str) -> OrderStatus:
        looked_up.append(order_id)
        raise BrokerError("rate limited", broker_name="fake")

    broker.get_order_status = rate_limited  # type: ignore[method-assign]
    clock.advance(minutes=1)
    trader.manage()

    assert looked_up == ["0000002"]
    assert "exit_resolved" not in _events(tmp_path)
    assert trader._state.flat == set()
    assert broker.cancelled == ["0000002"]  # stale exit cancelled, then re-priced
    assert [o.limit_price for o in _sells(broker)] == [Decimal("70000"), Decimal("69650")]

    del broker.get_order_status  # the API answers again
    broker.fill("0000003", "005930", price="69650")
    clock.advance(minutes=1)
    trader.manage()
    resolved = [r for r in _rows(tmp_path) if r["event"] == "exit_resolved"]
    assert [(r["order_id"], r["reason"]) for r in resolved] == [("0000003", "filled")]
    assert trader._state.flat == {"005930"}
    assert len(_sells(broker)) == 2


async def test_order_not_found_on_exit_marks_flat(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _exit_resting_at_1500(tmp_path, broker)

    def gone(order_id: str) -> OrderStatus:
        raise OrderNotFoundError(f"Order not found: {order_id}", broker_name="fake")

    broker.get_order_status = gone  # type: ignore[method-assign]
    for _ in range(3):
        clock.advance(minutes=1)
        trader.manage()

    resolved = [r for r in _rows(tmp_path) if r["event"] == "exit_resolved"]
    assert [(r["order_id"], r["reason"]) for r in resolved] == [("0000002", "gone")]
    assert trader._state.flat == {"005930"}
    assert len(_sells(broker)) == 1
    assert broker.cancelled == []


async def test_transient_status_error_keeps_a_stale_entry_open_until_it_can_cancel(
    tmp_path: Path,
) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())

    def down(_order_id: str) -> OrderStatus:
        raise BrokerError("network down", broker_name="fake")

    broker.get_order_status = down  # type: ignore[method-assign]
    clock.advance(minutes=5)
    trader.manage()  # TTL due, lookup fails: not resolved, not cancelled
    assert "entry_resolved" not in _events(tmp_path)
    assert broker.cancelled == []
    assert "0000001" in trader._state.open_entry_orders

    del broker.get_order_status
    clock.advance(seconds=10)
    trader.manage()
    assert broker.cancelled == ["0000001"]
    assert _events(tmp_path)[-1] == "entry_cancelled"
    assert trader._state.never_filled == {"005930"}


async def test_flat_ticker_frees_its_concurrent_position_slot(tmp_path: Path) -> None:
    """After our exit resolved, a holding in that ticker may be another party's:
    it must not count against `max_open_positions`."""
    ts = _ledger_ts
    _write_ledger(
        tmp_path,
        [
            {"ts": ts("10:00"), "event": "baseline", "positions": {}},
            {
                "ts": ts("10:00"),
                "event": "entry_submitted",
                "ticker": "000001",
                "order_id": "L1-entry",
                "limit": "70100",
                "quantity": 1,
                "signal_id": "s",
            },
            {
                "ts": ts("10:01"),
                "event": "entry_resolved",
                "ticker": "000001",
                "order_id": "L1-entry",
                "reason": "filled",
            },
            {
                "ts": ts("10:30"),
                "event": "exit_submitted",
                "ticker": "000001",
                "order_id": "L1-exit",
                "quantity": 1,
                "limit": "70000",
                "attempt": 0,
            },
            {
                "ts": ts("10:31"),
                "event": "exit_resolved",
                "ticker": "000001",
                "order_id": "L1-exit",
            },
        ],
    )
    broker, clock = FakeBroker(), Clock("11:00")
    broker.positions = {"000001": 1}  # bought by scalp-it / the user after our exit
    trader = _trader(tmp_path, broker, clock, limits=TradingLimits(max_open_positions=1))
    await trader.enter(_signal("000002"))
    assert [(o.ticker, o.side) for o in broker.orders] == [("000002", OrderSide.BUY)]


def test_rank_batch_orders_by_surprise_then_score() -> None:
    a, b, c = _signal("000001"), _signal("000002"), _signal("000003")
    ranked = rank_batch([(a, 0, 0.9), (b, 1, 0.2), (c, 1, 0.5)])
    assert [s.ticker.value for s in ranked] == ["000003", "000002", "000001"]


# -- pyramiding (불타기) ----------------------------------------------------------


def _rising(until_minute: int = 25, step: int = 50) -> list[MinuteBar]:
    """09:01..09:MM closes 70000 +50/min, even volume: last close above VWAP, MA5 > MA20."""
    return _bars(*[(f"09:{m:02d}", 70000 + step * m, 100) for m in range(1, until_minute + 1)])


def _buys(broker: FakeBroker) -> list:
    return [o for o in broker.orders if o.side == OrderSide.BUY]


#: 불타기는 기본값으로 꺼져 있다. 이 절의 테스트는 켠 상태의 동작을 검증한다.
_PYRAMID = TradingLimits(add_on_min_gain=Decimal("0.01"))


async def test_add_on_is_off_by_default(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    assert len(_buys(broker)) == 1
    assert "add_on_submitted" not in _events(tmp_path)


async def test_add_on_buys_one_share_when_trend_holds(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}  # last close 71250: +1.6% vs 70100
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    buys = _buys(broker)
    assert [(o.quantity, o.order_type, o.limit_price) for o in buys[1:]] == [
        (1, OrderType.LIMIT, Decimal("70100"))
    ]
    assert "add_on_submitted" in _events(tmp_path)


async def test_add_on_happens_at_most_once_per_ticker(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    broker.fill("0000002", "005930")
    broker.bars = {"005930": _rising(28)}
    clock.advance(minutes=2)
    trader.manage()
    assert len(_buys(broker)) == 2


async def test_no_add_on_below_minimum_gain(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising(step=20)}  # last close 70500: +0.6%
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    assert len(_buys(broker)) == 1


async def test_no_add_on_with_kill_switch(tmp_path: Path) -> None:
    from daytrade_it.interfaces.mcp import tools

    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    tools._KILL_SWITCH_PATH.touch()
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    assert len(_buys(broker)) == 1


async def test_no_add_on_past_exposure_cap(tmp_path: Path) -> None:
    broker = FakeBroker()
    clock = Clock("09:01")
    trader = AutoTrader(
        broker,
        tmp_path / "ledger",
        live=True,
        clock=clock,
        limits=TradingLimits(
            max_trader_exposure=Decimal("100000"), add_on_min_gain=Decimal("0.01")
        ),
    )
    await trader.enter(_signal("005930"))
    broker.fill("0000001", "005930")
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    assert len(_buys(broker)) == 1


async def test_flatten_sells_both_shares_after_filled_add_on(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    broker.fill("0000002", "005930")
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()
    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert [(o.ticker, o.quantity) for o in sells] == [("005930", 2)]


async def test_unfilled_add_on_is_cancelled_and_original_share_still_sold(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()
    clock.advance(minutes=5)
    trader.manage()
    assert "0000002" in broker.cancelled
    assert "add_on_cancelled" in _events(tmp_path)
    clock.now = clock.now.replace(hour=15, minute=0)
    trader.manage()
    sells = [o for o in broker.orders if o.side == OrderSide.SELL]
    assert [(o.ticker, o.quantity) for o in sells] == [("005930", 1)]


async def test_vwap_exit_cancels_pending_add_on_first(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader, clock = await _held_from_0901(tmp_path, broker, _PYRAMID)
    broker.bars = {"005930": _rising()}
    clock.now = clock.now.replace(minute=26)
    trader.manage()  # add-on 0000002 pending
    # 급등 후 VWAP 아래로: 진입 +2% 이상, VWAP -1% 이탈
    broker.bars = {
        "005930": _bars(("09:01", 73000, 10000), ("09:05", 73000, 10000), ("09:27", 71600, 100))
    }
    clock.advance(minutes=2)
    trader.manage()
    assert "0000002" in broker.cancelled
    assert [o.side for o in broker.orders][-1] == OrderSide.SELL


# -- baseline metadata: what the replay needs to rerun the day (2026-10-05) ----


def test_limits_round_trip_through_strings() -> None:
    limits = TradingLimits(
        max_open_positions=2,
        vwap_exit_gap=None,
        add_on_min_gain=Decimal("0.01"),
        entry_order_ttl=dt.timedelta(minutes=5),
        entry_start=dt.time(9, 0, 30),
    )
    raw = limits_to_strings(limits)
    assert all(isinstance(v, str) for v in raw.values())
    assert raw["max_open_positions"] == "2" and raw["vwap_exit_gap"] == "None"
    assert raw["add_on_min_gain"] == "0.01" and raw["entry_start"] == "09:00:30"
    assert limits_from_strings(raw) == limits
    assert limits_from_strings(limits_to_strings(TradingLimits())) == TradingLimits()


def test_limits_from_strings_tolerates_a_newer_ledger_with_unknown_keys() -> None:
    raw = {**limits_to_strings(TradingLimits()), "future_knob": "1"}
    assert limits_from_strings(raw) == TradingLimits()


async def test_baseline_records_git_sha_limits_and_cash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auto_trader, "_git_sha", lambda: "deadbeef")
    limits = TradingLimits(max_open_positions=3, add_on_min_gain=Decimal("0.01"))
    broker, clock = FakeBroker(), Clock("10:00")
    await _trader(tmp_path, broker, clock, limits=limits).enter(_signal())
    [baseline] = [r for r in _rows(tmp_path) if r["event"] == "baseline"]
    assert baseline["positions"] == {}
    assert baseline["git_sha"] == "deadbeef"
    assert baseline["cash"] == "10000000"
    assert limits_from_strings(baseline["limits"]) == limits


async def test_baseline_without_account_or_git_still_lets_the_entry_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auto_trader, "_git_sha", lambda: None)

    class _NoAccountOnce(FakeBroker):
        calls = 0

        def get_account(self) -> Account:
            _NoAccountOnce.calls += 1
            if _NoAccountOnce.calls == 1:
                raise BrokerError("account down", broker_name="fake")
            return super().get_account()

    broker, clock = _NoAccountOnce(), Clock("10:00")
    await _trader(tmp_path, broker, clock).enter(_signal())
    [baseline] = [r for r in _rows(tmp_path) if r["event"] == "baseline"]
    assert baseline["cash"] is None and baseline["git_sha"] is None
    assert _events(tmp_path) == ["baseline", "entry_submitted"]


def test_git_sha_is_a_commit_hash_or_none() -> None:
    sha = auto_trader._git_sha()
    assert sha is None or (len(sha) == 40 and int(sha, 16) >= 0)


class _CountingBroker(FakeBroker):
    """Counts `get_positions` calls (one Kiwoom kt00018 each on the shared app key)."""

    def __post_init__(self) -> None:
        super().__post_init__()
        self.position_calls = 0

    def get_positions(self) -> list[Position]:
        self.position_calls += 1
        return super().get_positions()


def _poller_tick(trader: AutoTrader) -> dict[str, int] | None:
    """What the poller does every 30 s: `manage()`, then the held-ticker pin refresh."""
    trader.manage()
    return trader._own_holdings()


async def test_held_tickers_after_manage_cost_no_second_positions_call(tmp_path: Path) -> None:
    """The pin refresh repeated manage()'s holdings call on every tick (~710 a day)."""
    broker, clock = _CountingBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    broker.position_calls = 0
    trader.manage()
    assert (trader.last_held, broker.position_calls) == ({"005930"}, 1)


@pytest.mark.parametrize("hhmm", ["10:00", "15:10"])
def test_no_entry_day_tick_does_not_read_positions(tmp_path: Path, hhmm: str) -> None:
    """#26: with nothing bought today the answer is {} -- no positions lookup per tick."""
    broker, clock = _CountingBroker(), Clock(hhmm)
    broker.positions["000660"] = 7  # the user's own shares: never the trader's
    trader = _trader(tmp_path, broker, clock)
    for _ in range(3):
        assert _poller_tick(trader) == {}
        clock.advance(seconds=30)
    assert broker.position_calls == 0
    assert broker.orders == []


async def test_pending_entry_tick_still_reads_positions(tmp_path: Path) -> None:
    """An unfilled (pending) entry is in `entries`: its fill is only visible in positions."""
    broker, clock = _CountingBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal("005930"))
    assert trader._state.open_entry_orders  # resting, fill unknown
    broker.position_calls = 0
    assert _poller_tick(trader) == {}
    assert broker.position_calls >= 1
    broker.fill("0000001", "005930")
    broker.position_calls = 0
    assert _poller_tick(trader) == {"005930": 1}
    assert broker.position_calls >= 1


def test_damaged_day_without_restored_entry_still_reads_positions(tmp_path: Path) -> None:
    """#19 + #26: a damaged ledger may have lost the entry row -- positions are still read."""
    broker, clock = _CountingBroker(), Clock("10:00")
    broker.positions["005930"] = 1  # a lost entry that filled
    path = tmp_path / "ledger" / "2026-09-14.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text(
        '{"ts": "2026-09-14T09:00:00+09:00", "event": "baseline", "positions": {}}\n'
        '{"ts": "2026-09-14T09:59:00+09:00", "event": "entry_s\n',
        encoding="utf-8",
    )
    trader = _trader(tmp_path, broker, clock)
    trader.manage()
    assert trader._state.unreadable_lines == [2]
    assert trader._state.entries == {}
    broker.position_calls = 0
    assert trader._own_holdings() == {}  # nothing restored as ours: never sold
    assert broker.position_calls == 1


# -- ledger that cannot be written ------------------------------------------------


@pytest.fixture
def disk(monkeypatch: pytest.MonkeyPatch) -> dict[str, bool]:
    """`disk["full"] = True` makes every ledger append raise ENOSPC."""
    state = {"full": False}
    append = auto_trader.append_jsonl_line

    def maybe(path: Path, line: str) -> None:
        if state["full"]:
            raise OSError(28, "No space left on device")
        append(path, line)

    monkeypatch.setattr(auto_trader, "append_jsonl_line", maybe)
    return state


async def test_unwritten_entry_is_not_ordered_twice(tmp_path: Path, disk: dict[str, bool]) -> None:
    """The append raised before the entry was known in memory, so each signal bought again."""
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    trader._ensure_day()
    trader._ensure_baseline()
    disk["full"] = True
    for ticker in ("005930", "005930", "000660"):
        await trader.enter(_signal(ticker))
    assert [o.ticker for o in broker.orders] == ["005930"]

    clock.advance(minutes=30)  # the order is still tracked: cancelled at its TTL
    trader.manage()
    assert broker.cancelled == ["0000001"]

    disk["full"] = False
    trader.manage()
    assert _events(tmp_path) == ["baseline", "entry_submitted", "entry_cancelled"]
    await trader.enter(_signal("000660"))  # written again: entries resume
    assert [o.ticker for o in broker.orders] == ["005930", "000660"]


async def test_no_entry_when_the_baseline_cannot_be_written(
    tmp_path: Path, disk: dict[str, bool]
) -> None:
    broker = FakeBroker()
    disk["full"] = True
    await _trader(tmp_path, broker, Clock("10:00")).enter(_signal())
    assert broker.orders == []


async def test_a_ledger_error_of_any_kind_does_not_stop_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only OSError was caught, so another error made every manage() raise before exits."""
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")

    def broken(path: Path, line: str) -> None:
        raise ValueError("not an OSError")

    monkeypatch.setattr(auto_trader, "append_jsonl_line", broken)
    clock.now = clock.now.replace(hour=15, minute=19)
    trader.manage()
    assert [o.side for o in broker.orders] == [OrderSide.BUY, OrderSide.SELL]


async def test_unwritten_exit_is_not_sold_twice(tmp_path: Path, disk: dict[str, bool]) -> None:
    broker, clock = FakeBroker(), Clock("10:00")
    trader = _trader(tmp_path, broker, clock)
    await trader.enter(_signal())
    broker.fill("0000001", "005930")
    disk["full"] = True
    clock.now = clock.now.replace(hour=15, minute=19)
    trader.manage()
    clock.advance(seconds=30)
    trader.manage()
    assert [o.side for o in broker.orders] == [OrderSide.BUY, OrderSide.SELL]


async def test_daily_entry_cap_refuses_the_next_ticker(tmp_path: Path) -> None:
    broker = FakeBroker()
    trader = _trader(tmp_path, broker, Clock("10:00"), limits=TradingLimits(max_entries_per_day=1))
    await trader.enter(_signal("005930"))
    await trader.enter(_signal("000660"))
    assert [o.ticker for o in broker.orders] == ["005930"]


def test_add_on_disclosure_check_fails_closed_without_the_dart_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from daytrade_it.interfaces.mcp import tools

    monkeypatch.setattr(tools, "_DART_DB_PATH", tmp_path / "missing.db")
    assert _REAL_DISCLOSURE_BLOCKS("005930") is True
