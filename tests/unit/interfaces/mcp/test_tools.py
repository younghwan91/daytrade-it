"""Regression guard: MCP tools must relay handler-computed risk metrics, never
agent-computed ones (Task 12 / deep-research finding #6).

This test proves `get_signals()`'s `risk_reward_ratio` field is exactly the
value `domain/services/risk_manager.py::RiskManager.calculate_risk_reward`
computed for the same inputs -- i.e. the MCP response model is relaying an
already-computed domain value verbatim, not exposing raw
predicted_return/predicted_drawdown for an LLM/agent caller to "compute
Sharpe/risk-reward itself" from.

Also covers the Task 12 fix-review finding: a class docstring is invisible
to an actual MCP tool caller (`mcp_tool()` only registers name/description/
function), so `is_placeholder` is the only caller-visible field proving
whether numeric metrics are real or fabricated. `TrainingResult` still has
no real training pipeline wired up (Phase 5+), so `train_model()` must
keep returning `is_placeholder=True`. `BacktestResult` is different as of
Task 13: `backtest()` is now wired to a real `BacktestHandler`, so it must
return `is_placeholder=False` and relay the handler's actually-computed
metrics verbatim, never re-derive them inline.
"""

import inspect
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from daytrade_it.domain.entities.signal import SignalDirection, SignalSource, TradingSignal
from daytrade_it.domain.services.risk_manager import RiskManager
from daytrade_it.domain.value_objects import Confidence, Ticker
from daytrade_it.infrastructure.brokers.base import Account as BrokerAccount
from daytrade_it.infrastructure.brokers.base import (
    OrderResult,
    OrderStatusEnum,
)
from daytrade_it.infrastructure.persistence.repositories import SignalRepository
from daytrade_it.interfaces.mcp.tools import (
    MCPToolContext,
    analyze_ticker,
    backtest,
    execute_trade,
    get_news,
    get_price_history,
    get_signals,
    get_trade_history,
    train_model,
)


class _FakeSignalRepository:
    """Minimal async repository stub returning a fixed, pre-built signal."""

    def __init__(self, signals: list[TradingSignal]) -> None:
        self._signals = signals

    async def find_active(self, page: int = 1, page_size: int = 50) -> list[TradingSignal]:
        return self._signals[(page - 1) * page_size : page * page_size]


def test_fake_signal_repository_has_the_real_signature() -> None:
    """The old fake took filters the real one rejects, so the tool always answered []."""
    real = inspect.signature(SignalRepository.find_active).parameters
    assert list(inspect.signature(_FakeSignalRepository.find_active).parameters) == list(real)


class _BrokenSignalRepository:
    async def find_active(self, page: int = 1, page_size: int = 50) -> list[TradingSignal]:
        raise ConnectionError("db down")


@pytest.mark.asyncio
@pytest.mark.parametrize("repository", [None, _BrokenSignalRepository()])
async def test_get_signals_never_reports_a_failure_as_no_signals(
    monkeypatch: pytest.MonkeyPatch, repository: object
) -> None:
    monkeypatch.setattr(MCPToolContext, "_instance", MCPToolContext(signal_repository=repository))
    with pytest.raises((ValueError, ConnectionError)):
        await get_signals()


@pytest.mark.asyncio
async def test_unwired_tools_do_not_answer_with_made_up_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(MCPToolContext, "_instance", MCPToolContext())
    analysis = await analyze_ticker("005930")
    assert (analysis.current_price, analysis.price_change_pct) == (None, None)
    with pytest.raises(NotImplementedError):
        await get_trade_history()


@pytest.mark.asyncio
async def test_get_signals_risk_reward_ratio_matches_handler_computation() -> None:
    """`Signal.risk_reward_ratio` from the MCP tool must equal a direct
    `RiskManager.calculate_risk_reward` call on the same predicted values --
    proving it's relayed from domain computation, not left for the agent
    to derive from `predicted_return`/`predicted_drawdown` itself.
    """
    predicted_return = 6.0
    predicted_drawdown = -3.0

    # This is the SAME computation path a real handler (SignalGenerator)
    # uses to populate TradingSignal.risk_reward_ratio -- calling it
    # directly here gives us the independently-computed expected value.
    risk_manager = RiskManager()
    expected_risk_reward = risk_manager.calculate_risk_reward(
        predicted_return=predicted_return,
        predicted_drawdown=predicted_drawdown,
    )

    signal = TradingSignal(
        ticker=Ticker(value="005930"),
        direction=SignalDirection.BUY,
        confidence=Confidence(value=0.8),
        source=SignalSource.COMPOSITE,
        predicted_return=Decimal(str(predicted_return)),
        predicted_drawdown=Decimal(str(predicted_drawdown)),
        risk_reward_ratio=Decimal(str(expected_risk_reward)),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    ctx = MCPToolContext(signal_repository=_FakeSignalRepository([signal]))
    MCPToolContext.set_instance(ctx)
    try:
        results = await get_signals(min_confidence=0.0, ticker="005930")
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert len(results) == 1
    returned = results[0]

    # The tool must relay the same value the handler/domain-service path
    # computed -- not a value re-derived (or invented) inline.
    assert returned.risk_reward_ratio == pytest.approx(expected_risk_reward)
    assert returned.risk_reward_ratio == pytest.approx(float(signal.risk_reward_ratio))
    assert returned.predicted_return == pytest.approx(predicted_return)
    assert returned.predicted_drawdown == pytest.approx(predicted_drawdown)


@pytest.mark.asyncio
async def test_backtest_tool_requires_tickers() -> None:
    """As of Task 13, `backtest()` runs a real engine against real KRX
    data -- it can no longer fabricate a response with no tickers given, so
    it must raise rather than silently return stub numbers.
    """
    with pytest.raises(ValueError, match="requires at least one ticker"):
        await backtest(strategy="composite", tickers=None, initial_capital=100000)


@pytest.mark.asyncio
async def test_backtest_tool_relays_real_handler_metrics_not_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """As of Task 13 (Phase 5), `backtest()` is wired to a real
    `BacktestHandler` and must relay its computed metrics verbatim, with
    `is_placeholder=False` -- the caller-visible signal (per the Task 12
    fix-review finding: a class docstring is invisible to an MCP caller)
    that these are genuine handler-computed numbers, not fabricated ones.
    A fake handler is injected via `MCPToolContext.backtest_handler` so
    this stays a unit test (no live DB dependency) while still proving the
    tool function relays rather than re-derives the numbers.
    """
    from daytrade_it.application.handlers.backtest import (
        BacktestMetrics,
    )
    from daytrade_it.application.handlers.backtest import (
        BacktestResult as HandlerBacktestResult,
    )

    expected_metrics = BacktestMetrics(
        total_return=Decimal("50000"),
        total_return_pct=Decimal("0.05"),
        annualized_return=Decimal("0.2"),
        sharpe_ratio=Decimal("1.35"),
        sortino_ratio=Decimal("1.7"),
        max_drawdown=Decimal("10000"),
        max_drawdown_pct=Decimal("0.02"),
        win_rate=Decimal("0.6"),
        profit_factor=Decimal("1.8"),
        total_trades=10,
        winning_trades=6,
        losing_trades=4,
        avg_win=Decimal("5000"),
        avg_loss=Decimal("2000"),
        avg_trade_duration_hours=Decimal("48"),
        best_trade=Decimal("9000"),
        worst_trade=Decimal("-3000"),
    )

    class _FakeBacktestHandler:
        async def handle(self, command):  # noqa: ANN001
            return HandlerBacktestResult(
                start_date=command.start_date,
                end_date=command.end_date,
                initial_capital=command.initial_capital,
                final_capital=command.initial_capital + expected_metrics.total_return,
                metrics=expected_metrics,
                trades=[],
                equity_curve=[],
            )

    monkeypatch.setattr("krx_quant_core.runtime.host.socket.gethostname", lambda: "simnode")
    ctx = MCPToolContext(backtest_handler=_FakeBacktestHandler())
    MCPToolContext.set_instance(ctx)
    try:
        result = await backtest(strategy="composite", tickers=["005930"], initial_capital=100000)
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert result.is_placeholder is False
    # Whole-branch review finding #3: engine real-ness (is_placeholder)
    # and strategy real-ness are different things -- the strategy being
    # simulated is still a demo stub regardless of engine wiring.
    assert result.strategy_is_placeholder is True
    # Every numeric field must be relayed verbatim from the handler's
    # BacktestMetrics, not re-derived inline in the tool function.
    assert result.sharpe_ratio == float(expected_metrics.sharpe_ratio)
    assert result.max_drawdown_pct == float(expected_metrics.max_drawdown_pct)
    assert result.win_rate == float(expected_metrics.win_rate)
    assert result.total_return_pct == float(expected_metrics.total_return_pct)
    assert result.total_trades == expected_metrics.total_trades
    assert result.winning_trades == expected_metrics.winning_trades
    assert result.losing_trades == expected_metrics.losing_trades

    # krx-quant-core start_run recorded the run (git sha, data range, config, result).
    import json  # noqa: PLC0415
    import os  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    runs_file = (
        Path(os.environ["KQC_RUNS_ROOT"]) / "research" / "runs" / "mcp-backtest-composite"
    ) / "RUNS.jsonl"
    start_row, end_row = (json.loads(x) for x in runs_file.read_text(encoding="utf-8").splitlines())
    assert start_row["config"]["tickers"] == ["005930"] and len(start_row["git_sha"]) == 40
    assert end_row["status"] == "ok"
    assert end_row["result"]["sharpe_ratio"] == float(expected_metrics.sharpe_ratio)


@pytest.mark.asyncio
async def test_train_model_tool_flags_placeholder_metrics_in_response_data() -> None:
    """Same pattern as `backtest()`: `train_model()` is not wired to a real
    training pipeline yet, so its `metrics` dict is a hardcoded stub.
    `is_placeholder=True` must be visible in the returned data.
    """

    class _StubModelTrainer:
        """Any truthy object satisfies `if not ctx.model_trainer` in
        train_model(); the placeholder path doesn't actually call it."""

    ctx = MCPToolContext(model_trainer=_StubModelTrainer())
    MCPToolContext.set_instance(ctx)
    try:
        result = await train_model(model_name="test-model")
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert result.is_placeholder is True


class _FakeQuote:
    def __init__(self, price: Decimal) -> None:
        self.last_price = price
        self.mid_price = price


class _FakeBroker:
    """Minimal broker stub for execute_trade() risk-gate wiring tests
    (whole-branch review finding #4)."""

    def __init__(self, account: BrokerAccount) -> None:
        self._account = account
        self.place_order_calls: list[object] = []

    def get_account(self) -> BrokerAccount:
        return self._account

    def get_quote(self, ticker: str) -> _FakeQuote:  # noqa: ARG002
        return _FakeQuote(Decimal("70000"))

    def get_positions(self) -> list:
        return []

    def place_order(self, order):  # noqa: ANN001
        self.place_order_calls.append(order)
        return OrderResult(
            order_id=str(UUID(int=1)),
            client_order_id=None,
            ticker=order.ticker,
            quantity=order.quantity,
            filled_quantity=order.quantity,
            side=order.side,
            order_type=order.order_type,
            status=OrderStatusEnum.FILLED,
            filled_avg_price=Decimal("70000"),
        )


def _make_signal_repository(
    direction: SignalDirection = SignalDirection.BUY,
) -> _FakeSignalRepository:
    signal = TradingSignal(
        ticker=Ticker(value="005930"),
        direction=direction,
        confidence=Confidence(value=0.8),
        source=SignalSource.COMPOSITE,
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    class _ById:
        async def get_by_id(self, _sig_id):  # noqa: ANN001
            return signal

    return _ById()


@pytest.mark.asyncio
async def test_execute_trade_rejects_when_risk_manager_disapproves() -> None:
    """Whole-branch review finding #4: RiskManager/RiskGate had zero
    production call sites. execute_trade() must now call
    RiskManager.validate_trade() before place_order() and refuse the
    trade (never touching the broker) when it's not approved -- here,
    insufficient buying power (a real, deterministic RiskManager check).
    """
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("1000000"),
        buying_power=Decimal("1"),  # far below the 20% min-buying-power check
        equity=Decimal("1000000"),
    )
    broker = _FakeBroker(account=account)

    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="rejected by risk gate"):
            await execute_trade(
                signal_id=str(UUID(int=0)),
                order_type="LIMIT",
                limit_price=70000.0,
            )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []  # never reached the broker


@pytest.mark.asyncio
async def test_execute_trade_places_order_when_risk_manager_approves() -> None:
    """Same wiring, opposite outcome: a healthy account clears the risk
    gate and the order is actually placed."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)

    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        result = await execute_trade(
            signal_id=str(UUID(int=0)),
            order_type="LIMIT",
            limit_price=70000.0,
        )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert len(broker.place_order_calls) == 1
    assert result.status == OrderStatusEnum.FILLED.value
    assert broker.place_order_calls[0].quantity == Decimal("1")


@pytest.mark.asyncio
async def test_execute_trade_rejects_market_orders() -> None:
    """kiwoom_broker's MARKET order-type code has never been verified
    against Kiwoom (live or mock) -- execute_trade must refuse it outright
    rather than let an untested code path reach the exchange."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)
    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="MARKET orders are disabled"):
            await execute_trade(signal_id=str(UUID(int=0)), order_type="MARKET")
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_rejects_limit_price_outside_band() -> None:
    """`_FakeBroker.get_quote` returns a reference price of 70000; a limit
    price more than 3% away must be refused before place_order()."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)
    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="deviates"):
            await execute_trade(
                signal_id=str(UUID(int=0)),
                order_type="LIMIT",
                limit_price=100000.0,  # ~43% above the 70000 reference
            )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_rejects_duplicate_entry() -> None:
    """Already holding the signal's ticker must refuse a second BUY entry
    (scalp-it C-2/C-3 pattern) -- close_position is the exit path, not a
    second execute_trade call."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)

    class _ExistingPosition:
        ticker = "005930"
        quantity = Decimal("1")

    broker.get_positions = lambda: [_ExistingPosition()]  # type: ignore[method-assign]

    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="Already holding"):
            await execute_trade(
                signal_id=str(UUID(int=0)),
                order_type="LIMIT",
                limit_price=70000.0,
            )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_rejects_sell_without_holding() -> None:
    """KRX retail accounts cannot short: a SELL signal on a ticker with no
    held position must be refused before place_order()."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)  # get_positions() -> []
    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(SignalDirection.SELL),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="Not holding"):
            await execute_trade(
                signal_id=str(UUID(int=0)),
                order_type="LIMIT",
                limit_price=70000.0,
            )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_refuses_when_kill_switch_active(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """`_KILL_SWITCH_PATH` existing must refuse every order, before any
    other check runs."""
    from daytrade_it.interfaces.mcp import tools as tools_module

    kill_switch = tmp_path / "live_STOP"
    kill_switch.write_text("stop", encoding="utf-8")
    monkeypatch.setattr(tools_module, "_KILL_SWITCH_PATH", kill_switch)

    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)
    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        with pytest.raises(ValueError, match="Kill switch active"):
            await execute_trade(
                signal_id=str(UUID(int=0)),
                order_type="LIMIT",
                limit_price=70000.0,
            )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_get_news_not_wired_to_real_source() -> None:
    """Whole-branch review finding #2: get_news() used to silently return
    [] (or serve stale Tiingo/US data) when no news source was
    configured. It must now raise, pointing at the real gap, rather than
    look like a working-but-empty result."""
    with pytest.raises(NotImplementedError, match="Toss/DART"):
        await get_news(ticker="005930")


@pytest.mark.asyncio
async def test_get_price_history_not_wired_to_real_source() -> None:
    with pytest.raises(NotImplementedError, match="KRX price source"):
        await get_price_history(ticker="005930")


@pytest.mark.asyncio
async def test_execute_trade_accepts_real_kiwoom_order_numbers() -> None:
    """Kiwoom order numbers look like "0012345". Building the result used
    to call UUID(order_id) and raise *after* the order was accepted."""
    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)
    original = broker.place_order

    def place_with_kiwoom_id(order):  # noqa: ANN001, ANN202
        result = original(order)
        result.order_id = "0012345"
        return result

    broker.place_order = place_with_kiwoom_id  # type: ignore[method-assign]
    MCPToolContext.set_instance(
        MCPToolContext(
            signal_repository=_make_signal_repository(), broker=broker, risk_manager=RiskManager()
        )
    )
    try:
        result = await execute_trade(
            signal_id=str(UUID(int=0)), order_type="LIMIT", limit_price=70000.0
        )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    assert result.broker_order_id == "0012345"


@pytest.mark.asyncio
async def test_close_position_sells_with_limit_for_kiwoom_positions() -> None:
    """KiwoomBroker positions carry side="". close_position used to send
    a BUY for them (and a MARKET order); it must SELL with a LIMIT."""
    from daytrade_it.infrastructure.brokers.base import OrderSide, OrderType, Position
    from daytrade_it.interfaces.mcp.tools import close_position

    account = BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )
    broker = _FakeBroker(account=account)
    broker.get_positions = lambda: [  # type: ignore[method-assign]
        Position(ticker="005930", quantity=Decimal(2), average_price=Decimal("70000"))
    ]
    MCPToolContext.set_instance(MCPToolContext(broker=broker))
    try:
        await close_position(ticker="005930", limit_price=70000.0, quantity=1)
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]

    order = broker.place_order_calls[0]
    assert order.side == OrderSide.SELL
    assert order.order_type == OrderType.LIMIT
    assert order.quantity == Decimal(1)


# -- DART disclosure gate on the live entry path --------------------------------


def _healthy_account() -> BrokerAccount:
    return BrokerAccount(
        account_id="acct-1",
        cash=Decimal("10000000"),
        buying_power=Decimal("10000000"),
        equity=Decimal("10000000"),
    )


def _add_disclosure(db_path, code: str, report_nm: str) -> None:  # noqa: ANN001
    import datetime as _dt  # noqa: PLC0415
    import sqlite3  # noqa: PLC0415

    from daytrade_it.infrastructure.brokers.base import now_kst  # noqa: PLC0415

    con = sqlite3.connect(db_path)
    con.execute(
        "INSERT INTO disclosures VALUES (?, ?, ?, '', 'K', ?, '', 0)",
        (report_nm, (now_kst() - _dt.timedelta(days=1)).strftime("%Y%m%d"), code, report_nm),
    )
    con.commit()
    con.close()


async def _buy(broker: _FakeBroker, direction: SignalDirection = SignalDirection.BUY):  # noqa: ANN202
    ctx = MCPToolContext(
        signal_repository=_make_signal_repository(direction),
        broker=broker,
        risk_manager=RiskManager(),
    )
    MCPToolContext.set_instance(ctx)
    try:
        return await execute_trade(
            signal_id=str(UUID(int=0)), order_type="LIMIT", limit_price=70000.0
        )
    finally:
        MCPToolContext.set_instance(None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_execute_trade_refuses_entry_on_hard_dart_disclosure(
    _fresh_empty_dart_db,  # noqa: ANN001
) -> None:
    _add_disclosure(_fresh_empty_dart_db, "005930", "횡령ㆍ배임혐의발생")
    broker = _FakeBroker(account=_healthy_account())

    with pytest.raises(ValueError, match="횡령"):
        await _buy(broker)

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_ignores_mechanical_halt(_fresh_empty_dart_db) -> None:  # noqa: ANN001
    _add_disclosure(_fresh_empty_dart_db, "005930", "주권매매거래정지 (단일판매공급계약)")
    broker = _FakeBroker(account=_healthy_account())

    await _buy(broker)

    assert len(broker.place_order_calls) == 1


@pytest.mark.asyncio
async def test_execute_trade_refuses_entry_when_disclosure_data_missing(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    from daytrade_it.interfaces.mcp import tools  # noqa: PLC0415

    monkeypatch.setattr(tools, "_DART_DB_PATH", tmp_path / "missing" / "dart.db")
    broker = _FakeBroker(account=_healthy_account())

    with pytest.raises(ValueError, match="disclosure data unavailable"):
        await _buy(broker)

    assert broker.place_order_calls == []


@pytest.mark.asyncio
async def test_execute_trade_refuses_entry_when_disclosure_data_stale(
    _fresh_empty_dart_db,  # noqa: ANN001
) -> None:
    import os  # noqa: PLC0415
    import time  # noqa: PLC0415

    old = time.time() - 31 * 60
    os.utime(_fresh_empty_dart_db, (old, old))
    broker = _FakeBroker(account=_healthy_account())

    with pytest.raises(ValueError, match="stale"):
        await _buy(broker)

    assert broker.place_order_calls == []


# -- broker reads before the order (#21, A-11) ----------------------------------------


class _FailingReadBroker(_FakeBroker):
    """`_FakeBroker` whose `method` raises after `ok_calls` successful calls."""

    def __init__(self, method: str, ok_calls: int = 0) -> None:
        super().__init__(account=_healthy_account())
        self._method, self._ok_left = method, ok_calls

    def _maybe_fail(self, method: str) -> None:
        if method != self._method:
            return
        if self._ok_left > 0:
            self._ok_left -= 1
            return
        raise ConnectionError(f"{method}: kiwoom read timed out")

    def get_quote(self, ticker: str) -> _FakeQuote:
        self._maybe_fail("get_quote")
        return super().get_quote(ticker)

    def get_account(self) -> BrokerAccount:
        self._maybe_fail("get_account")
        return super().get_account()

    def get_positions(self) -> list:
        self._maybe_fail("get_positions")
        return super().get_positions()


@pytest.mark.parametrize(
    ("method", "ok_calls", "read"),
    [
        ("get_quote", 0, "quote"),  # price band
        ("get_positions", 0, "holdings"),  # duplicate-entry guard
        ("get_account", 0, "account"),  # risk gate
        ("get_positions", 1, "positions"),  # risk gate
    ],
)
@pytest.mark.asyncio
async def test_execute_trade_pre_order_read_failure_raises_pre_order_read_error(
    method: str, ok_calls: int, read: str
) -> None:
    """A failed read before `place_order` is a `PreOrderReadError` (no order sent), not a
    bare exception that AutoTrader would record as `entry_unknown`."""
    from daytrade_it.shared.errors import BrokerError, PreOrderReadError  # noqa: PLC0415

    broker = _FailingReadBroker(method, ok_calls)

    with pytest.raises(PreOrderReadError, match="no order sent") as info:
        await _buy(broker)

    assert broker.place_order_calls == []
    assert info.value.details["read"] == read
    assert isinstance(info.value, BrokerError)
    assert not isinstance(info.value, ValueError)
    assert isinstance(info.value.__cause__, ConnectionError)


@pytest.mark.asyncio
async def test_execute_trade_place_order_failure_is_not_a_pre_order_read_error() -> None:
    """A failure in `place_order` itself keeps propagating as-is (order may be live)."""
    from daytrade_it.shared.errors import PreOrderReadError  # noqa: PLC0415

    class _PlaceFails(_FakeBroker):
        def place_order(self, order):  # noqa: ANN001, ANN202
            self.place_order_calls.append(order)
            raise ConnectionError("response lost after send")

    broker = _PlaceFails(account=_healthy_account())

    with pytest.raises(ConnectionError) as info:
        await _buy(broker)

    assert not isinstance(info.value, PreOrderReadError)
    assert len(broker.place_order_calls) == 1
