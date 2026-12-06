"""Row schemas of the AutoTrader JSONL ledger (`data/auto_trader[_paper]/<date>.jsonl`).

One row per line: the header ``ts``, ``event``, ``live`` followed by the event's payload
keys, in the order the payload TypedDict declares them. ``AutoTrader._record`` writes
``{"ts": ..., "event": ..., "live": ..., **payload}`` with ``json.dumps``, so these
TypedDicts describe the file exactly -- every value is already JSON-native (Decimal
prices are written as strings).

They are plain dicts at runtime: typing the producers changes no byte of the ledger.
Readers (the forward gate, replay, replay parity, ``AutoTrader._apply`` on restart)
do not validate against them; ``tests/unit/application/trading/test_ledger_schema.py``
checks rows the existing scenarios write, so a producer that drifts from its schema
fails CI.
"""

from typing import Any, Literal, TypedDict

#: Keys every row starts with, in this order.
LEDGER_HEADER_KEYS: tuple[str, ...] = ("ts", "event", "live")


class LedgerHeader(TypedDict):
    """The keys ``AutoTrader._record`` puts first in every row.

    Attributes:
        ts: Clock time of the row (ISO 8601, KST offset).
        event: Event name, a key of ``LEDGER_PAYLOAD_SCHEMAS``.
        live: Whether the trader was constructed with ``live=True``.
    """

    ts: str
    event: str
    live: bool


class BaselinePayload(TypedDict):
    """``baseline``: the day's holdings snapshot and replay inputs, once per day.

    Attributes:
        positions: Ticker -> shares held before the first order.
        git_sha: ``git rev-parse HEAD`` of the running checkout, or None.
        limits: ``TradingLimits`` encoded by ``limits_to_strings``.
        cash: Deposit cash as a Decimal string, or None if the lookup failed.
    """

    positions: dict[str, int]
    git_sha: str | None
    limits: dict[str, str]
    cash: str | None


class EntryDryRunPayload(TypedDict):
    """``entry_dry_run``: an entry the trader would have sent when not live.

    Attributes:
        ticker: Six-digit KRX code.
        limit: Limit price (the ask) as a Decimal string.
        signal_id: The entry signal's UUID.
    """

    ticker: str
    limit: str
    signal_id: str


class EntryRefusedPayload(TypedDict):
    """``entry_refused``: ``execute_trade`` refused before ordering (``ValueError``).

    Attributes:
        ticker: Six-digit KRX code.
        reason: The refusal message.
    """

    ticker: str
    reason: str


class EntryReadFailedPayload(TypedDict):
    """``entry_read_failed``: a broker read before ordering failed; no order was sent.

    Raised by ``execute_trade`` as ``PreOrderReadError`` (quote, holdings, account or
    positions read). Unlike ``entry_unknown`` the ticker is not marked entered: a later
    signal for it may still enter, after its own no-chase and pre-order checks.

    Attributes:
        ticker: Six-digit KRX code.
        error: The exception message (names the failed read).
        signal_id: The entry signal's UUID.
    """

    ticker: str
    error: str
    signal_id: str


class EntryUnknownPayload(TypedDict):
    """``entry_unknown``: ``execute_trade`` raised; the order may or may not be live.

    Attributes:
        ticker: Six-digit KRX code.
        error: The exception message.
        signal_id: The entry signal's UUID.
    """

    ticker: str
    error: str
    signal_id: str


class EntrySubmittedPayload(TypedDict):
    """``entry_submitted``: an entry order accepted by the broker.

    Attributes:
        ticker: Six-digit KRX code.
        order_id: Broker order number, or None when the broker returned none.
        limit: Limit price (the ask) as a Decimal string.
        quantity: Shares ordered (always 1, ``execute_trade``'s cap).
        signal_id: The entry signal's UUID.
    """

    ticker: str
    order_id: str | None
    limit: str
    quantity: int
    signal_id: str


class OrderResolvedPayload(TypedDict):
    """``entry_resolved``, ``add_on_resolved``, ``exit_resolved``: nothing left to watch.

    Attributes:
        order_id: Broker order number.
        ticker: Six-digit KRX code.
        reason: ``filled``, ``gone``, or the cancel reason (``ttl``, ``flatten``, ``exit``).
    """

    order_id: str
    ticker: str
    reason: str


class EntryCancelledPayload(TypedDict):
    """``entry_cancelled``: a resting entry the broker confirmed cancelled.

    Attributes:
        order_id: Broker order number.
        ticker: Six-digit KRX code.
        reason: Why it was cancelled (``ttl`` or ``flatten``).
        filled: Shares filled before the cancel.
    """

    order_id: str
    ticker: str
    reason: str
    filled: int


class FillPayload(TypedDict):
    """``fill``: the broker reported an order done with an average price.

    Attributes:
        ticker: Six-digit KRX code.
        order_id: Broker order number.
        side: ``SELL`` for exits, else ``BUY``.
        quantity: Shares filled.
        avg_price: Average fill price as a Decimal string.
        role: Which order it was: ``entry``, ``add_on`` or ``exit``.
    """

    ticker: str
    order_id: str
    side: Literal["BUY", "SELL"]
    quantity: int
    avg_price: str
    role: Literal["entry", "add_on", "exit"]


class ExitSignalPayload(TypedDict):
    """``exit_signal``: an early-exit rule fired before ``flatten_at``.

    Attributes:
        ticker: Six-digit KRX code.
        reason: ``vwap_break``, ``stall`` or ``breakeven``.
        close: Last completed close (the gain for ``stall``) as a string.
        vwap: Session VWAP (the peak gain for ``breakeven``) as a string; "None" if unset.
    """

    ticker: str
    reason: str
    close: str
    vwap: str


class AddOnDryRunPayload(TypedDict):
    """``add_on_dry_run``: a pyramid add-on the trader would have sent when not live.

    Attributes:
        ticker: Six-digit KRX code.
        limit: Limit price (the ask) as a Decimal string.
    """

    ticker: str
    limit: str


class AddOnFailedPayload(TypedDict):
    """``add_on_failed``: the add-on order raised at the broker.

    Attributes:
        ticker: Six-digit KRX code.
        error: The exception message.
    """

    ticker: str
    error: str


class AddOnSubmittedPayload(TypedDict):
    """``add_on_submitted``: an add-on order accepted by the broker.

    Attributes:
        ticker: Six-digit KRX code.
        order_id: Broker order number.
        limit: Limit price (the ask) as a Decimal string.
    """

    ticker: str
    order_id: str
    limit: str


class AddOnCancelledPayload(TypedDict):
    """``add_on_cancelled``: a resting add-on the broker confirmed cancelled.

    Attributes:
        order_id: Broker order number.
        ticker: Six-digit KRX code.
        reason: Why it was cancelled (``ttl``, ``exit`` or ``flatten``).
    """

    order_id: str
    ticker: str
    reason: str


class OvernightPositionsPayload(TypedDict):
    """``overnight_positions``: shares the trader still held at shutdown.

    Attributes:
        positions: Ticker -> shares.
    """

    positions: dict[str, int]


class ExitCancelledPayload(TypedDict):
    """``exit_cancelled``: our cancel of a stale exit, confirmed (a re-priced sell follows).

    Attributes:
        order_id: Broker order number.
        ticker: Six-digit KRX code.
    """

    order_id: str
    ticker: str


class ExitDryRunPayload(TypedDict):
    """``exit_dry_run``: a sell the trader would have sent when not live.

    Attributes:
        ticker: Six-digit KRX code.
        quantity: Shares to sell.
        limit: Limit price as a Decimal string.
        attempt: Exit orders already sent for the ticker today.
    """

    ticker: str
    quantity: int
    limit: str
    attempt: int


class ExitFailedPayload(TypedDict):
    """``exit_failed``: the sell order raised at the broker.

    Attributes:
        ticker: Six-digit KRX code.
        error: The exception message.
        attempt: Exit orders already sent for the ticker today.
    """

    ticker: str
    error: str
    attempt: int


class ExitSubmittedPayload(TypedDict):
    """``exit_submitted``: a sell order accepted by the broker.

    Attributes:
        ticker: Six-digit KRX code.
        order_id: Broker order number.
        quantity: Shares to sell.
        limit: Limit price as a Decimal string.
        attempt: Exit orders already sent for the ticker before this one.
    """

    ticker: str
    order_id: str
    quantity: int
    limit: str
    attempt: int


#: Any payload ``AutoTrader._record`` accepts.
LedgerPayload = (
    BaselinePayload
    | EntryDryRunPayload
    | EntryRefusedPayload
    | EntryReadFailedPayload
    | EntryUnknownPayload
    | EntrySubmittedPayload
    | OrderResolvedPayload
    | EntryCancelledPayload
    | FillPayload
    | ExitSignalPayload
    | AddOnDryRunPayload
    | AddOnFailedPayload
    | AddOnSubmittedPayload
    | AddOnCancelledPayload
    | OvernightPositionsPayload
    | ExitCancelledPayload
    | ExitDryRunPayload
    | ExitFailedPayload
    | ExitSubmittedPayload
)

#: Every event name the trader writes, with its payload schema.
LEDGER_PAYLOAD_SCHEMAS: dict[str, Any] = {
    "baseline": BaselinePayload,
    "entry_dry_run": EntryDryRunPayload,
    "entry_refused": EntryRefusedPayload,
    "entry_read_failed": EntryReadFailedPayload,
    "entry_unknown": EntryUnknownPayload,
    "entry_submitted": EntrySubmittedPayload,
    "entry_resolved": OrderResolvedPayload,
    "entry_cancelled": EntryCancelledPayload,
    "fill": FillPayload,
    "exit_signal": ExitSignalPayload,
    "add_on_dry_run": AddOnDryRunPayload,
    "add_on_failed": AddOnFailedPayload,
    "add_on_submitted": AddOnSubmittedPayload,
    "add_on_resolved": OrderResolvedPayload,
    "add_on_cancelled": AddOnCancelledPayload,
    "overnight_positions": OvernightPositionsPayload,
    "exit_cancelled": ExitCancelledPayload,
    "exit_dry_run": ExitDryRunPayload,
    "exit_failed": ExitFailedPayload,
    "exit_submitted": ExitSubmittedPayload,
    "exit_resolved": OrderResolvedPayload,
}


def ledger_row_keys(event: str) -> tuple[str, ...]:
    """The keys of one ``event`` row, in file order (header first).

    Args:
        event: Event name, a key of ``LEDGER_PAYLOAD_SCHEMAS``.

    Returns:
        ``LEDGER_HEADER_KEYS`` followed by the payload schema's keys.

    Raises:
        KeyError: If ``event`` is not a ledger event.
    """
    return (*LEDGER_HEADER_KEYS, *LEDGER_PAYLOAD_SCHEMAS[event].__annotations__)
