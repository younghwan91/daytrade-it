"""`CorePaperBroker` -- paper trading on real quotes, fills from krx-quant-core.

`news_signal_poller.py --execute --paper` runs the same `AutoTrader` as live,
but hands it this broker instead of the live `KiwoomBroker`:

* **Market data is real and read-only**: `get_quote` / `get_minute_bars` go
  to the wrapped data broker (the live `KiwoomBroker`, which only *reads*
  here -- this class never calls its `place_order` / `cancel_order`).
* **Orders never leave the process**: `place_order` / `cancel_order` /
  `get_order_status` / `get_positions` are served by krx-quant-core's
  `execution.paper.PaperBroker`, the same fill model its replay engine uses.
* Every `get_quote(ticker)` is fed to `PaperBroker.on_quote` (bid, ask,
  last), so resting paper orders fill against real quotes -- as often as
  AutoTrader looks at the ticker (entries, exit checks each manage tick).
  `get_order_status` and `get_positions` first re-quote the tickers that
  have resting paper orders: AutoTrader checks a pending entry through those
  two calls without quoting it again, so without the refresh a paper entry
  could only ever be cancelled at its TTL.
* `get_account().cash` is a paper balance: the starting `cash` minus buy
  fills plus sell fills (costs are not deducted -- the paper fill model
  doesn't, and AutoTrader only uses cash to size a 1-share cap).

Mapping to `BrokerInterface`: `order_id` is `"<run id>-<core ord_no>"`, e.g.
"3f9a1c2e-P000001". The core broker numbers orders from P000001 again in every
process, so after a daemon crash-restart the ledger restored from disk would
hold ids that new orders reuse (A-04): AutoTrader's fill poll would pin one
ticker's fill on another and the forward gate, which pairs ledger rows by
order id, would score the wrong trade. The run id (random, fixed per
instance) keeps ids unique across restarts; an id from an earlier process is
unknown here. The core broker has no partial fills, so a status is SUBMITTED
(resting, nothing filled), FILLED (all filled) or CANCELLED. An unknown order
id raises `OrderNotFoundError` (a `BrokerError`) from `get_order_status`, like
`KiwoomBroker` does for an order its lookup did not list, and makes
`cancel_order` return False. Only
LIMIT orders are accepted (MARKET is refused, same as live execute_trade).
Limit prices are rounded to a valid tick exactly like `KiwoomBroker`
(`round_to_tick(price, KOSPI)`, rounded down) before they reach the paper book.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from uuid import uuid4

from krx_quant_core.execution.events import Fill
from krx_quant_core.execution.orders import OrderIntent
from krx_quant_core.execution.paper import PaperBroker

from daytrade_it.domain.entities.stock import Exchange
from daytrade_it.domain.services.tick_size import round_to_tick
from daytrade_it.infrastructure.brokers.base import (
    Account,
    BrokerInterface,
    MinuteBar,
    Order,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderStatusEnum,
    OrderType,
    Position,
    Quote,
    now_kst,
)
from daytrade_it.shared.errors import OrderNotFoundError, OrderRejectedError

__all__ = ["DEFAULT_PAPER_CASH", "CorePaperBroker"]

DEFAULT_PAPER_CASH = Decimal(10_000_000)
_BROKER_NAME = "core-paper"


@dataclass
class _Tracked:
    """One paper order this broker handed out, and what became of it.

    Attributes:
        order: The `Order` AutoTrader placed.
        intent: The core `OrderIntent` submitted to the paper book.
        submitted_at: Submission time from the broker's clock (KST).
        ord_no: The core broker's own order number.
        fill: The core fill, once it happens.
        cancelled: True once a cancel succeeded.
    """

    order: Order
    intent: OrderIntent
    submitted_at: dt.datetime
    #: The core broker's own number ("P000001"); only it is passed back to the core.
    ord_no: str
    fill: Fill | None = None
    cancelled: bool = False


class CorePaperBroker(BrokerInterface):
    """Real read-only market data + krx-quant-core paper fills.

    See the module docstring for the order-id format and status mapping.
    """

    #: Positions come only from this instance's in-memory core ``PaperBroker``, which
    #: starts empty and changes only on fills of orders placed through this instance
    #: (``PaperBroker._apply_fill``); nothing else can hold or sell a paper share.
    positions_exclusive = True

    def __init__(
        self,
        data_broker: BrokerInterface,
        *,
        cash: Decimal = DEFAULT_PAPER_CASH,
        paper: PaperBroker | None = None,
        clock: Callable[[], dt.datetime] = now_kst,
        run_id: str | None = None,
    ) -> None:
        """Wrap a read-only data broker with a krx-quant-core paper book.

        Args:
            data_broker: Broker that serves real quotes and minute bars (only read).
            cash: Starting paper cash (KRW).
            paper: Core paper broker; defaults to `fill_basis="through"`, no latency.
            clock: Returns the current time (KST) for quotes and submissions.
            run_id: Order-id prefix; defaults to 8 random hex characters.
        """
        self._data = data_broker
        self._paper = paper or PaperBroker(fill_basis="through", latency_sec=0.0)
        self._cash = Decimal(cash)
        self._clock = clock
        #: Prefix of every order id this instance hands out (A-04). Random, not
        #: from `clock`: two processes started in the same second must differ.
        self._run_id = run_id or uuid4().hex[:8]
        #: Keyed by the prefixed order id AutoTrader sees.
        self._orders: dict[str, _Tracked] = {}
        #: Last seen price per ticker, the mark for `get_positions`.
        self._marks: dict[str, Decimal] = {}

    def _order_id(self, ord_no: str) -> str:
        """Build the order id AutoTrader sees from a core order number.

        Args:
            ord_no: Core broker order number, e.g. "P000001".

        Returns:
            `"<run id>-<ord_no>"`.
        """
        return f"{self._run_id}-{ord_no}"

    # -- connection: the data broker's ----------------------------------------

    def connect(self) -> bool:
        """Connect the data broker unless it is already connected.

        Returns:
            True if the data broker is (now) connected.
        """
        return True if self._data.is_connected else self._data.connect()

    def disconnect(self) -> None:
        """Disconnect the data broker."""
        self._data.disconnect()

    @property
    def is_connected(self) -> bool:
        """Report the data broker's connection state.

        Returns:
            True if the data broker is connected.
        """
        return self._data.is_connected

    # -- market data: real, and fed to the paper broker ------------------------

    def get_quote(self, ticker: str) -> Quote:
        """Fetch a real quote and feed it to the paper book, recording any fills.

        Args:
            ticker: Six-digit KRX code.

        Returns:
            The data broker's quote, unchanged.

        Raises:
            BrokerError: Propagated from the data broker's `get_quote`.
        """
        quote = self._data.get_quote(ticker)
        mark = quote.last_price or quote.mid_price
        if mark and mark > 0:
            self._marks[ticker] = mark
        last = float(quote.last_price) if quote.last_price is not None else None
        fills = self._paper.on_quote(
            ticker, self._clock(), float(quote.bid), float(quote.ask), last=last
        )
        for fill in fills:
            self._record_fill(fill)
        return quote

    def get_minute_bars(self, ticker: str, day: dt.date | None = None) -> list[MinuteBar]:
        """Delegate minute bars to the data broker.

        Args:
            ticker: Six-digit KRX code.
            day: Session date; None means today.

        Returns:
            The data broker's minute bars, oldest first.

        Raises:
            BrokerError: Propagated from the data broker.
            NotImplementedError: If the data broker has no chart feed.
        """
        return self._data.get_minute_bars(ticker, day)

    # -- account / positions: paper -------------------------------------------

    def get_account(self) -> Account:
        """Report the paper cash balance.

        Returns:
            Account "PAPER" whose cash, buying power and equity all equal paper cash (KRW).
        """
        return Account(
            account_id="PAPER", cash=self._cash, buying_power=self._cash, equity=self._cash
        )

    def get_positions(self) -> list[Position]:
        """Re-quote tickers with resting orders, then list paper holdings.

        Each position is marked at the last quote seen for it (else its average price), as
        `KiwoomBroker` and `SimBroker` do: `RiskManager.check_total_exposure` counts a position
        without a price as 0 KRW, so unmarked holdings switched the exposure cap off in paper.

        Returns:
            Positions with positive quantity from the core paper book.

        Raises:
            BrokerError: Propagated from the data broker's `get_quote`.
        """
        self._refresh_resting()
        return [
            Position(
                ticker=h.code,
                quantity=Decimal(h.qty),
                average_price=Decimal(str(h.avg_price)),
                current_price=self._marks.get(h.code, Decimal(str(h.avg_price))),
            )
            for h in self._paper.holdings().values()
            if h.qty > 0
        ]

    # -- orders: paper ----------------------------------------------------------

    def place_order(self, order: Order) -> OrderResult:
        """Submit a tick-rounded LIMIT order to the paper book.

        Args:
            order: Order to place; must be LIMIT with a limit price.

        Returns:
            OrderResult in SUBMITTED status with a run-prefixed order id.

        Raises:
            OrderRejectedError: If the order is not LIMIT, has no limit price, or
                the core paper broker rejects it.
        """
        if order.order_type != OrderType.LIMIT or order.limit_price is None:
            raise OrderRejectedError(
                message="paper broker accepts LIMIT orders only",
                broker_name=_BROKER_NAME,
                symbol=order.ticker,
            )
        intent = OrderIntent(
            side="buy" if order.side == OrderSide.BUY else "sell",
            code=order.ticker,
            qty=int(order.quantity),
            # Same tick rounding the live KiwoomBroker applies to ord_uv, so a
            # paper limit rests at the price a live order would have used.
            price=int(round_to_tick(order.limit_price, Exchange.KOSPI)),
        )
        result = self._paper.submit(intent)
        if not result.ok or result.ord_no is None:
            raise OrderRejectedError(
                message=f"paper order rejected: {result.blocked_reason or result.return_msg}",
                broker_name=_BROKER_NAME,
                symbol=order.ticker,
            )
        now = self._clock()
        order_id = self._order_id(result.ord_no)
        self._orders[order_id] = _Tracked(
            order=order, intent=intent, submitted_at=now, ord_no=result.ord_no
        )
        return OrderResult(
            order_id=order_id,
            client_order_id=order.client_order_id,
            ticker=order.ticker,
            quantity=order.quantity,
            filled_quantity=Decimal(0),
            side=order.side,
            order_type=order.order_type,
            status=OrderStatusEnum.SUBMITTED,
            limit_price=order.limit_price,
            submitted_at=now,
        )

    def cancel_order(self, order_id: str) -> bool:
        """Cancel a resting paper order.

        Args:
            order_id: Run-prefixed order id returned by `place_order`.

        Returns:
            True if cancelled; False if unknown, already filled or cancelled, or
            the core cancel returned a non-zero code.
        """
        tracked = self._orders.get(order_id)
        if tracked is None or tracked.fill is not None or tracked.cancelled:
            return False
        result = self._paper.cancel(tracked.ord_no, tracked.intent)
        if result.return_code != 0:
            return False
        tracked.cancelled = True
        return True

    def get_order_status(self, order_id: str) -> OrderStatus:
        """Report a paper order's status, re-quoting its ticker first if it rests.

        Args:
            order_id: Run-prefixed order id returned by `place_order`.

        Returns:
            OrderStatus that is FILLED, CANCELLED or SUBMITTED.

        Raises:
            OrderNotFoundError: If the order id is unknown to this instance
                (including ids from an earlier process).
            BrokerError: Propagated from the data broker's `get_quote`.
        """
        tracked = self._orders.get(order_id)
        if tracked is None:
            raise OrderNotFoundError(
                f"Order not found: {order_id}", broker_name=_BROKER_NAME, order_id=order_id
            )
        if tracked.fill is None and not tracked.cancelled:
            self._refresh_resting(tracked.order.ticker)
        qty = tracked.order.quantity
        if tracked.fill is not None:
            return OrderStatus(
                order_id=order_id,
                status=OrderStatusEnum.FILLED,
                filled_quantity=Decimal(tracked.fill.qty),
                remaining_quantity=qty - tracked.fill.qty,
                filled_avg_price=Decimal(tracked.fill.price),
                updated_at=tracked.fill.ts,
            )
        if tracked.cancelled:
            return OrderStatus(
                order_id=order_id,
                status=OrderStatusEnum.CANCELLED,
                filled_quantity=Decimal(0),
                remaining_quantity=Decimal(0),
            )
        return OrderStatus(
            order_id=order_id,
            status=OrderStatusEnum.SUBMITTED,
            filled_quantity=Decimal(0),
            remaining_quantity=qty,
        )

    def _refresh_resting(self, ticker: str | None = None) -> None:
        """Quote each ticker with a resting paper order (or just `ticker`).

        Args:
            ticker: Limit the refresh to this ticker; None refreshes all.
        """
        codes = {o.code for o in self._paper.open_orders()}
        for code in sorted(codes if ticker is None else codes & {ticker}):
            self.get_quote(code)

    def _record_fill(self, fill: Fill) -> None:
        """Move paper cash by the fill notional and attach the fill to its order.

        Args:
            fill: Core fill; a buy reduces cash, a sell adds to it (no costs).
        """
        notional = Decimal(fill.price) * fill.qty
        self._cash += -notional if fill.side == "buy" else notional
        tracked = self._orders.get(self._order_id(fill.ord_no))
        if tracked is not None:
            tracked.fill = fill
