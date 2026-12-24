"""Automated execution for news signals: enter 1 share, flat by the close.

Mirrors the rules that were evaluated (docs/research/2026-09-13-news-prompt-
eval.md, docs/research/2026-09-15-news-policy-optimization.md on branch
feat/exit-rule-eval): enter after the news; exit early when a position that
gained >= +2% breaks 1% below the session VWAP (1-minute bars), otherwise at
the session close. No fixed stop-loss or take-profit -- both lost to holding
in the evaluation, and with a 1-share cap the loss per position is bounded by
the share price. The poller ranks each polled batch with `rank_batch` before
entering, so when the slots fill at the open the highest-`surprise` names get
them.

Pyramiding (불타기, from 2026-09-15): once per ticker, 1 more share when the
position is up >= +1% and the last completed 1-minute close is above the
session VWAP with MA5 > MA20. It cannot go through `execute_trade` (that
refuses a BUY on a held ticker), so it goes straight to the broker with the
entry safeguards rebuilt here: 1 share LIMIT at the ask, kill switch, DART
hard-disclosure gate (fail-closed), +/-3% band vs the last close, deposit
cash, and a cap on what the trader holds (`max_trader_exposure`).

Safety design follows scalp-it's order-safety audit
(scalp-it docs/research/manju/41-order-safety-audit.md):

- C-1 live gate: orders go out only when constructed with `live=True`, which
  the poller sets only from two explicit CLI flags (`--execute
  --confirm-real`). No env var can turn it on.
- C-2 user holdings: a holdings snapshot is taken once per day before the
  first order and kept in the ledger. Tickers held in it are never bought,
  and exits sell at most `held - baseline`, so the user's own shares are
  never sold.
- A-02 finished tickers: once a ticker's exit order resolves (filled, or gone
  from the unfilled list), the ticker is `flat` for the rest of the day and
  nothing more is sold. `held - baseline` cannot tell the trader's share from
  one scalp-it or the user buys later on the shared account; a share of ours
  that is still there is logged by `report_leftovers`, never sold blind. A
  stale exit is re-sent only after the broker confirms its cancel
  (`exit_cancelled`); a refused cancel waits for the next tick (A-08).
  "Gone" means the broker raised `OrderNotFoundError` (its lookup worked and
  the order was not listed); any other status-lookup error (rate limit on the
  shared app key, network) resolves nothing and is retried on a later tick.
- C-3 size: every entry goes through `execute_trade` (1-share hard cap,
  LIMIT-only, price band, kill switch, duplicate-entry and risk gates);
  one entry per ticker per day; daily and concurrent caps below.
- C-4/N-1 exits: sells go straight to the broker as LIMIT orders at the
  bid, bypassing entry gates and the kill switch -- blocking an exit would
  strand a position.
- N-2 crashes: every broker call is caught; one rejected order never stops
  the loop.
- N-3 fills: fills are judged from account positions, never from "the order
  is no longer in the unfilled list".
- Unknown outcome: if `execute_trade` raises unexpectedly (order may or may
  not be live), the ticker is marked entered so it is never retried. A failed
  broker read before the order (`PreOrderReadError`: no order was sent) is
  recorded as `entry_read_failed` instead and does not block the ticker.
- Fills (2026-10): open entry / add-on / exit orders are polled once per
  `exit_check_every`; when the broker reports the order done with an average
  price, a `fill` row (ticker, order_id, side, quantity, avg_price, role) is
  written so the forward gate can score actual fills instead of rebuilding
  them from minute bars. The poll never decides anything: a status error
  leaves entries to the TTL path above, and only exits are marked resolved
  when their order has vanished (Kiwoom's unfilled list drops filled and
  cancelled orders alike, without a price).

State lives in an append-only JSONL ledger per trading day, so a crash-
restart resumes with the same baseline, entries, and exits. A ledger line that
cannot be read back (a write cut by a crash or a full disk) is skipped and the
rest restored; since the skipped line may have been an order, the trader then
makes no new entries or add-ons that day. On a shared real account it sends no
sells either (a lost exit or fill row could make it sell another program's
share, A-02); only the in-process paper book, whose positions are this
process's alone (`positions_exclusive`), keeps exiting what was restored.
Holdings above baseline that no restored entry explains (a lost entry that
filled) and unsold positions are logged at ERROR every few minutes and at
shutdown (#19).
Appends first end a truncated last line so new rows stay readable. The day's
`baseline` row also carries what a replay needs to rerun the day with the
code and limits that actually traded it (2026-10-05): the git sha of the
running checkout (`git rev-parse HEAD`, null if unavailable), the
`TradingLimits` as strings (`limits_to_strings`), and the deposit cash the
account reported before the first order.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools
import json
import subprocess
import types
import typing
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from daytrade_it.application.trading.ledger_schema import (
    AddOnCancelledPayload,
    AddOnDryRunPayload,
    AddOnFailedPayload,
    AddOnSubmittedPayload,
    BaselinePayload,
    EntryCancelledPayload,
    EntryDryRunPayload,
    EntryReadFailedPayload,
    EntryRefusedPayload,
    EntrySubmittedPayload,
    EntryUnknownPayload,
    ExitCancelledPayload,
    ExitDryRunPayload,
    ExitFailedPayload,
    ExitSignalPayload,
    ExitSubmittedPayload,
    FillPayload,
    LedgerPayload,
    OrderResolvedPayload,
    OvernightPositionsPayload,
)
from daytrade_it.domain.entities.signal import SignalDirection, TradingSignal
from daytrade_it.domain.services.risk_manager import RiskConfig, RiskManager
from daytrade_it.infrastructure.brokers.base import (
    BrokerInterface,
    MinuteBar,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    now_kst,
)
from daytrade_it.shared.errors import OrderNotFoundError, PreOrderReadError
from daytrade_it.shared.jsonl import MAX_LOGGED_LINE_NUMBERS, append_jsonl_line, read_jsonl
from daytrade_it.shared.killswitch import stop_file_active
from daytrade_it.shared.logging import get_logger

logger = get_logger(__name__)

#: Regular session open (KST). Kiwoom also returns NXT pre-market bars; the exit and
#: add-on rules count only bars from here, as evaluated.
_REGULAR_SESSION_OPEN = dt.time(9, 0)

#: Deposit cash must cover the ask times this (fees and slippage headroom); Kiwoom's
#: orderable amount includes margin, so the check uses deposit cash.
_CASH_BUFFER = Decimal("1.01")

#: Moving-average windows (1-minute closes) of the add-on trend check: MA5 > MA20.
_ADD_ON_MA_FAST = 5
_ADD_ON_MA_SLOW = 20

#: Shares per add-on order, and the most the trader sells of a ticker: one entry share,
#: two after an add-on.
_ADD_ON_QUANTITY = Decimal(1)
_SHARES_PER_ENTRY = 1
_SHARES_AFTER_ADD_ON = 2

#: core `RiskGate.check_total_exposure` allows `max_position_value` times this, so
#: `max_trader_exposure` is divided by it to set the account-exposure cap.
_EXPOSURE_MULT = 10

#: `git rev-parse HEAD` timeout for the baseline row, seconds.
_GIT_SHA_TIMEOUT_S = 5

#: On a damaged-ledger day, how often `manage` re-logs (at ERROR) the holdings the restored
#: ledger cannot account for and, on a shared account, the positions whose exits are suspended.
_DAMAGED_REPORT_EVERY = dt.timedelta(minutes=5)


@dataclass(frozen=True)
class TradingLimits:
    """Entry, exit and exposure limits of the auto trader (rationale in the field comments).

    Attributes:
        max_order_notional: Maximum KRW value of one entry order.
        max_open_positions: Maximum concurrent positions held by the trader.
        max_entries_per_day: Maximum entries per trading day.
        entry_start: Earliest entry time (KST).
        entry_end: Latest entry time (KST).
        entry_order_ttl: How long an unfilled entry order may rest before it is cancelled.
        flatten_at: Time (KST) from which every position is sold.
        exit_retry_after: Wait before a stale exit order is cancelled and re-priced.
        exit_discount_step: Extra discount below the bid per exit retry (fraction).
        exit_discount_cap: Maximum exit discount below the bid (fraction).
        exit_check_every: Interval between minute-bar checks per held ticker.
        stall_exit_minutes: Minutes without a new high before the stall exit fires.
        add_on_price_band: Maximum add-on price distance from the last close (fraction).
        max_trader_exposure: Cap in KRW on the limit value the trader holds.
    """

    max_order_notional: Decimal = Decimal("400000")
    #: 5 from 2026-09-15 (user directive): on 09-14 a cap of 2 filled at
    #: 09:00 and skipped ~25 later signals, so the forward sample was 2 trades.
    #: Still bounded: scalp-it trades the same Kiwoom account and cash (~1.1M
    #: KRW deposit), and RiskManager's exposure check rejects new entries once
    #: the account holds more than ~500k KRW of value.
    max_open_positions: int = 5
    max_entries_per_day: int = 10
    entry_start: dt.time = dt.time(9, 0, 30)
    #: Leave time for the move the eval measured (entry -> close).
    entry_end: dt.time = dt.time(14, 30)
    entry_order_ttl: dt.timedelta = dt.timedelta(minutes=5)
    #: 15:00, with 1-minute retries that get more aggressive, so there are
    #: ~20 attempts before continuous trading ends at 15:20 and the closing
    #: auction (15:20-15:30) is a last chance. It was 15:10 with 3-minute
    #: retries while the daemon stopped at 15:20: a 15:19 attempt that didn't
    #: fill left the share held overnight.
    flatten_at: dt.time = dt.time(15, 0)
    exit_retry_after: dt.timedelta = dt.timedelta(minutes=1)
    #: Each retry prices further below the bid, capped. A sell limit below the
    #: bid still fills at the best bid in continuous trading; the cap bounds
    #: how far a thin book or the closing auction can take it.
    exit_discount_step: Decimal = Decimal("0.005")
    exit_discount_cap: Decimal = Decimal("0.02")
    #: Early exit: sell when the last completed 1-minute close is at least
    #: `vwap_exit_min_gain` above the entry limit and more than
    #: `vwap_exit_gap` below the session VWAP (close x volume from 09:00).
    #: Chosen out-of-fold in 5 of 6 leave-one-day-out folds; +0.63%p per
    #: trade over holding to the close, better on 5 of 6 days. None disables.
    vwap_exit_gap: Decimal | None = Decimal("0.01")
    vwap_exit_min_gain: Decimal = Decimal("0.02")
    #: One ka10080 call per held ticker per interval (<= 5 per minute); the
    #: token is shared with scalp-it's live loop.
    exit_check_every: dt.timedelta = dt.timedelta(minutes=1)
    #: Pyramiding: out-of-fold over 6 days with the +3% no-chase cap, +144.9%p
    #: vs +92.4%p without it, better on 5 of 6 days; +1% chosen in 6/6 folds.
    #: 본절 손절: 한 번 이 이상 올랐던 포지션은 손실로 끝내지 않는다. 되돌아와
    #: 본전선(진입가 + `breakeven_buffer`)에 닿으면 판다. 사용자 지시
    #: 2026-09-16 -- 09-16 실매매에서 다섯 종목 모두 +1.51%~+14.19% 까지 갔다가
    #: 전부 마이너스로 끝났다. None 이면 끔.
    #: 트레일링(운영 풀 7일에서 +39,915 -> -547)과 달리 진입가 아래로는 자르지
    #: 않고 이익이 난 뒤에만 켜지므로, 되돌림에 털리는 폭이 훨씬 좁다.
    breakeven_after_gain: Decimal | None = None
    #: 왕복 수수료·거래세(매도 ~0.18% + 수수료)를 덮는 만큼 본전선을 올린다.
    breakeven_buffer: Decimal = Decimal("0.003")
    #: 주춤 익절: 이익 구간에서 `stall_minutes` 분 동안 고점을 새로 못 쓰면 판다.
    #: 사용자 지시 2026-09-16 -- "저항에 부딪치거나 주춤거리면 그냥 익절해,
    #: 오르면 피라미딩이고." 오르는 동안에는 고점이 갱신되어 걸리지 않는다.
    #: None 이면 끔.
    stall_exit_min_gain: Decimal | None = None
    stall_exit_minutes: int = 5
    #: 불타기 끔(2026-09-23 사용자 지시). 두 책에서 모두 보유보다 나빴다:
    #: -63.0 vs -35.1 bp, -81.9 vs -50.6 bp (feat/rl-exit-seq).
    add_on_min_gain: Decimal | None = None
    add_on_price_band: Decimal = Decimal("0.03")
    #: 1,000,000 KRW, user-approved 2026-09-15 for pyramiding. Caps add-ons
    #: (limit value of entries + add-ons not yet exited) and sets the
    #: RiskManager account-exposure check that gates entries (was ~500k).
    #: The deposit-cash check still applies (cash is shared with scalp-it).
    max_trader_exposure: Decimal = Decimal("1000000")


_NONE = "None"


def limits_to_strings(limits: TradingLimits) -> dict[str, str]:
    """Every `TradingLimits` field as a string the ledger can hold.

    Decimal -> its str, dt.time -> isoformat, dt.timedelta -> total seconds,
    int -> str, None -> "None". `limits_from_strings` inverts it exactly.

    Args:
        limits: The limits to encode.

    Returns:
        Field name -> encoded string.
    """
    out: dict[str, str] = {}
    for f in dataclasses.fields(limits):
        v = getattr(limits, f.name)
        if v is None:
            out[f.name] = _NONE
        elif isinstance(v, dt.timedelta):
            out[f.name] = str(v.total_seconds())
        elif isinstance(v, dt.time):
            out[f.name] = v.isoformat()
        else:
            out[f.name] = str(v)
    return out


def _decode_limit(tp: Any, raw: str, name: str) -> Any:
    """Decode one ``limits_to_strings`` value back to its field type.

    Args:
        tp: The field's resolved type hint (``X`` or ``X | None``).
        raw: Encoded value.
        name: Field name, for error messages.

    Returns:
        The decoded value (Decimal, timedelta, time, int or None).

    Raises:
        ValueError: If ``raw`` is "None" for a non-optional field, the field type is
            unsupported, or ``raw`` does not parse as that type.
    """
    if raw == _NONE:
        if type(None) in typing.get_args(tp):
            return None
        raise ValueError(f"limits.{name}: null is not allowed")
    if typing.get_origin(tp) in (typing.Union, types.UnionType):
        (tp,) = [a for a in typing.get_args(tp) if a is not type(None)]
    if tp is Decimal:
        return Decimal(raw)
    if tp is dt.timedelta:
        return dt.timedelta(seconds=float(raw))
    if tp is dt.time:
        return dt.time.fromisoformat(raw)
    if tp is int:
        return int(raw)
    raise ValueError(f"limits.{name}: unsupported field type {tp!r}")


def limits_from_strings(raw: Mapping[str, str]) -> TradingLimits:
    """The `TradingLimits` a ledger `baseline.limits` row encodes.

    Keys the current dataclass does not know are ignored (a ledger written by
    a newer checkout), missing keys take today's defaults.

    Args:
        raw: Field name -> encoded string, as written by ``limits_to_strings``.

    Returns:
        The decoded limits.

    Raises:
        ValueError: If a known field's value cannot be decoded.
    """
    hints = typing.get_type_hints(TradingLimits)
    known = {f.name for f in dataclasses.fields(TradingLimits)}
    return TradingLimits(**{k: _decode_limit(hints[k], v, k) for k, v in raw.items() if k in known})


@functools.cache
def _git_sha() -> str | None:
    """`git rev-parse HEAD` of this checkout, or None (no git, detached copy, timeout).

    Returns:
        The commit sha, or None.
    """
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=_GIT_SHA_TIMEOUT_S,
            check=False,
        )
    except Exception:
        return None
    sha = proc.stdout.strip()
    return sha if proc.returncode == 0 and sha else None


@dataclass
class _DayState:
    """In-memory state of one trading day, rebuilt from the ledger on restart.

    Attributes:
        baseline: Holdings snapshot (ticker -> shares) taken before the first order.
        entries: Entry rows by ticker.
        open_entry_orders: Entry orders still resting, by ticker.
        exits: Latest exit order row by ticker.
        exit_attempts: Exit orders sent per ticker.
        add_ons: Add-on (pyramid) rows by ticker.
        open_add_on_orders: Add-on orders still polled for a fill, by ticker.
    """

    baseline: dict[str, int] | None = None
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    open_entry_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    exits: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Entry cancelled with zero fill: any later holding of that ticker is
    #: the user's (e.g. bought by hand), not the trader's.
    never_filled: set[str] = field(default_factory=set)
    exit_attempts: dict[str, int] = field(default_factory=dict)
    add_ons: dict[str, dict[str, Any]] = field(default_factory=dict)
    open_add_on_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Exit orders still polled for a fill price; popped on `exit_resolved`
    #: and on `exit_cancelled` (our own cancel before a re-priced retry).
    open_exit_orders: dict[str, dict[str, Any]] = field(default_factory=dict)
    #: Tickers whose exit order resolved (`exit_resolved`): the trader is done
    #: with them today. Any later holding above baseline may be another
    #: party's (scalp-it, the user) and is never sold (A-02).
    flat: set[str] = field(default_factory=set)
    #: 1-based ledger line numbers that could not be restored (truncated or invalid
    #: JSON, or a row `_apply` could not use); ``[0]`` when the file could not be read.
    #: Non-empty means the state may be missing an order, so no new buys today (#19).
    unreadable_lines: list[int] = field(default_factory=list)


def rank_batch(items: list[tuple[TradingSignal, int, float]]) -> list[TradingSignal]:
    """Entry order for one poll's signals: v2 `surprise` desc, then news score desc.

    At the open one poll yields more BUYs than there are slots; ranking by
    surprise beat random picks out-of-fold (+1.92 vs +1.37%p per trade).

    Args:
        items: ``(signal, surprise, news score)`` triples.

    Returns:
        The signals in entry order (stable for ties).
    """
    return [s for s, _, _ in sorted(items, key=lambda x: (-x[1], -x[2]))]


def vwap_exit_hit(
    bars: list[MinuteBar], entry: Decimal, now: dt.datetime, gap: Decimal, min_gain: Decimal
) -> tuple[bool, Decimal | None, Decimal | None]:
    """(hit, last completed close, VWAP). Only bars whose minute has ended count.

    Args:
        bars: The day's 1-minute bars (naive KST timestamps).
        entry: Entry price in KRW.
        now: Current time; bars starting at or after its minute are excluded.
        gap: Exit when the close is more than this fraction below the session VWAP.
        min_gain: ...and at least this fraction above ``entry``.

    Returns:
        ``(hit, last completed close, session VWAP from 09:00)``; ``(False, None, None)``
        when there are no completed regular-session bars, no volume or ``entry <= 0``.
    """
    minute = now.replace(tzinfo=None, second=0, microsecond=0)
    # Regular session only, as evaluated: Kiwoom also returns NXT pre/after-market bars.
    done = [b for b in bars if b.ts.time() >= _REGULAR_SESSION_OPEN and b.ts < minute]
    volume = sum(b.volume for b in done)
    if not done or volume <= 0 or entry <= 0:
        return False, None, None
    vwap = sum(b.close * b.volume for b in done) / volume
    close = done[-1].close
    hit = close / entry - 1 >= min_gain and close / vwap - 1 < -gap
    return hit, close, vwap


def _entry_time(entry_row: dict[str, Any]) -> dt.datetime | None:
    """진입 기록의 체결/제출 시각, 못 읽으면 None (그 경우 규칙을 건너뛴다).

    시각을 모를 때 0 시로 떨어지면 하루 전체가 '진입 이후'가 되어 규칙이
    오전 고점을 물고 오작동한다 -- 모르면 쏘지 않는 쪽이 안전하다.

    Args:
        entry_row: Ledger entry row with an ISO ``ts``.

    Returns:
        The entry time, or None when ``ts`` is missing or unparseable.
    """
    raw = entry_row.get("ts")
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(str(raw))
    except ValueError:
        return None


def _after_entry(
    bars: list[MinuteBar], now: dt.datetime, entered_at: dt.datetime
) -> tuple[list[MinuteBar], list[MinuteBar]]:
    """(완료된 정규장 봉 전부, 그중 진입 이후 봉).

    진입 분의 봉은 체결 **전** 고가를 담을 수 있으므로 진입 다음 분부터 센다
    (`feat/a-plan` 의 `exit_rule_hit` 트레일링 규칙과 같은 처리). 이 구분이
    없으면 오후에 산 포지션이 오전 고점을 자기 고점으로 착각한다.

    Args:
        bars: The day's 1-minute bars (naive KST timestamps).
        now: Current time; bars starting at or after its minute are excluded.
        entered_at: Entry time; bars from the following minute count as after entry.

    Returns:
        ``(completed regular-session bars, those after the entry minute)``.
    """
    minute = now.replace(tzinfo=None, second=0, microsecond=0)
    done = [b for b in bars if b.ts.time() >= _REGULAR_SESSION_OPEN and b.ts < minute]
    after = entered_at.replace(tzinfo=None, second=0, microsecond=0) + dt.timedelta(minutes=1)
    return done, [b for b in done if b.ts >= after]


def breakeven_stop_hit(
    bars: list[MinuteBar],
    entry: Decimal,
    now: dt.datetime,
    arm_gain: Decimal,
    buffer: Decimal,
    entered_at: dt.datetime,
) -> tuple[bool, Decimal | None, Decimal | None]:
    """(hit, peak gain so far, last completed close) for the break-even stop.

    사용자 원칙(2026-09-16): "익절이 될 걸 손실로 바꾸진 않아 절대." 한 번
    `arm_gain` 이상 올랐던 포지션은 손실로 끝내지 않는다 -- 되돌아와 본전선에
    닿으면 판다. `buffer` 는 왕복 수수료·세금만큼 본전선을 위로 올려, 본전에
    팔았는데 실제로는 마이너스가 되는 것을 막는다.

    트레일링과 다른 점: 진입가 아래로는 절대 자르지 않고, 이익이 난 뒤에만
    켜진다. 완료된 1분봉만 본다(vwap_exit_hit 과 같은 규칙).

    Args:
        bars: The day's 1-minute bars (naive KST timestamps).
        entry: Entry price in KRW.
        now: Current time; only completed bars count.
        arm_gain: Peak gain (fraction) since entry that arms the stop.
        buffer: Fraction above ``entry`` that defines the break-even line.
        entered_at: Entry time; the peak counts bars from the following minute.

    Returns:
        ``(hit, peak gain since entry, last completed close)``; ``(False, None, None)`` when
        there are no completed bars after entry or ``entry <= 0``.
    """
    done, since = _after_entry(bars, now, entered_at)
    if not done or not since or entry <= 0:
        return False, None, None
    peak_gain = max(b.high for b in since) / entry - 1
    close = done[-1].close
    if peak_gain < arm_gain:
        return False, peak_gain, close
    return close <= entry * (1 + buffer), peak_gain, close


def stall_exit_hit(
    bars: list[MinuteBar],
    entry: Decimal,
    now: dt.datetime,
    min_gain: Decimal,
    stall_minutes: int,
    entered_at: dt.datetime,
) -> tuple[bool, Decimal | None]:
    """(hit, gain at the last completed close) for the stall / resistance exit.

    사용자 원칙(2026-09-16): "저항에 부딪치거나 주춤거리면 그냥 익절해, 오르면
    피라미딩이고." 이익 구간에서 고점을 `stall_minutes` 분 동안 새로 못 쓰면
    움직임이 멈춘 것으로 보고 익절한다. 오르는 동안에는 고점이 계속 갱신되므로
    걸리지 않는다 -- 그때는 `add_on_hit` 이 피라미딩을 맡는다.

    손실 구간에서는 켜지지 않는다(그쪽은 `breakeven_stop_hit` 과 손절의 몫).
    완료된 1분봉만 본다.

    Args:
        bars: The day's 1-minute bars (naive KST timestamps).
        entry: Entry price in KRW.
        now: Current time; only completed bars count.
        min_gain: Minimum gain (fraction) at the last close for the exit to fire.
        stall_minutes: Window of recent post-entry bars that must not make a new high.
        entered_at: Entry time; only bars from the following minute are compared.

    Returns:
        ``(hit, gain at the last completed close)``; ``(False, None)`` when there are not
        more than ``stall_minutes`` post-entry bars, ``entry <= 0`` or ``stall_minutes <= 0``.
    """
    done, since = _after_entry(bars, now, entered_at)
    # 고점 비교는 진입 이후 봉만으로 한다. 오전 고점을 기준으로 삼으면 오후에
    # 산 포지션은 그 고점을 넘을 일이 없어 "이익이 나자마자 매도"로 퇴화한다.
    if len(since) <= stall_minutes or not done or entry <= 0 or stall_minutes <= 0:
        return False, None
    close = done[-1].close
    gain = close / entry - 1
    if gain < min_gain:
        return False, gain
    recent = since[-stall_minutes:]
    earlier_peak = max(b.high for b in since[:-stall_minutes])
    # 최근 stall_minutes 분 안에 이전 고점을 넘지 못했다 = 주춤.
    return max(b.high for b in recent) <= earlier_peak, gain


def add_on_hit(bars: list[MinuteBar], entry: Decimal, now: dt.datetime, min_gain: Decimal) -> bool:
    """Up >= min_gain vs entry, last completed close above VWAP, MA5 > MA20.

    Args:
        bars: The day's 1-minute bars (naive KST timestamps).
        entry: Entry price in KRW.
        now: Current time; only completed regular-session bars count.
        min_gain: Minimum gain (fraction) of the last close over ``entry``.

    Returns:
        True when all three conditions hold; False with fewer than 20 completed bars, no
        volume or ``entry <= 0``.
    """
    minute = now.replace(tzinfo=None, second=0, microsecond=0)
    done = [b for b in bars if b.ts.time() >= _REGULAR_SESSION_OPEN and b.ts < minute]
    volume = sum(b.volume for b in done)
    if len(done) < _ADD_ON_MA_SLOW or volume <= 0 or entry <= 0:
        return False
    close = done[-1].close
    vwap = sum(b.close * b.volume for b in done) / volume
    ma5 = sum(b.close for b in done[-_ADD_ON_MA_FAST:]) / _ADD_ON_MA_FAST
    ma20 = sum(b.close for b in done[-_ADD_ON_MA_SLOW:]) / _ADD_ON_MA_SLOW
    return close / entry - 1 >= min_gain and close > vwap and ma5 > ma20


def _disclosure_blocks(ticker: str) -> bool:
    """True if a hard-severity DART filing exists or the data can't vouch (fail-closed).

    Args:
        ticker: Six-digit KRX code.

    Returns:
        Whether the add-on must be blocked.
    """
    from daytrade_it.infrastructure.external.dart_disclosure_db import (  # noqa: PLC0415
        DartDisclosureDB,
        DisclosureDataUnavailable,
    )
    from daytrade_it.interfaces.mcp import tools  # noqa: PLC0415

    try:
        return DartDisclosureDB(tools._DART_DB_PATH).hard_disclosure(ticker) is not None
    except DisclosureDataUnavailable:
        return True


def _kill_switch_on() -> bool:
    """Whether the MCP tools' kill-switch file is active.

    Returns:
        True when trading is stopped by the kill switch.
    """
    from daytrade_it.interfaces.mcp import tools  # noqa: PLC0415

    return stop_file_active(tools._KILL_SWITCH_PATH)


class _SignalLookup:
    """Minimal `signal_repository` for `execute_trade`'s `get_by_id`."""

    def __init__(self) -> None:
        """Start with no signals."""
        self._signals: dict[UUID, TradingSignal] = {}

    def put(self, signal: TradingSignal) -> None:
        """Store a signal so ``execute_trade`` can look it up.

        Args:
            signal: The signal to store.
        """
        self._signals[signal.id] = signal

    async def get_by_id(self, signal_id: UUID) -> TradingSignal | None:
        """Return a stored signal.

        Args:
            signal_id: The signal's id.

        Returns:
            The signal, or None if it was never stored.
        """
        return self._signals.get(signal_id)


class AutoTrader:
    """Enters news BUY signals 1 share at a time and flattens the positions by the close.

    See the module docstring for the entry, exit and safety rules.
    """

    def __init__(
        self,
        broker: BrokerInterface,
        ledger_dir: Path,
        *,
        live: bool,
        limits: TradingLimits | None = None,
        clock: Callable[[], dt.datetime] = now_kst,
    ) -> None:
        """Create a trader.

        Args:
            broker: Broker used for quotes, account, positions and orders.
            ledger_dir: Directory of the per-day JSONL ledgers.
            live: Send real orders when True; otherwise entries and add-ons are dry runs.
            limits: Trading limits; ``TradingLimits()`` defaults when None.
            clock: Returns the current KST time.
        """
        self._broker = broker
        self._live = live
        self._limits = limits or TradingLimits()
        self._clock = clock
        self._ledger_dir = ledger_dir
        self._signals = _SignalLookup()
        self._day: dt.date | None = None
        self._state = _DayState()
        #: In-memory only: after a restart the first check simply runs at once.
        self._last_exit_check: dict[str, dt.datetime] = {}
        self._last_fill_check: dict[str, dt.datetime] = {}
        #: Tickers held at the last successful holdings read (`_own_holdings`), for callers
        #: that must not cost another read on the app key shared with scalp-it.
        self.last_held: frozenset[str] = frozenset()
        #: Rows applied in memory whose write failed (file, line), oldest first (`_flush`).
        self._unwritten: list[tuple[Path, str]] = []
        #: Last damaged-ledger report (`_report_damaged_day`); in-memory, like the above.
        self._last_damage_report: dt.datetime | None = None

    # -- ledger ----------------------------------------------------------------

    def _ledger_path(self, day: dt.date) -> Path:
        """Ledger file of one trading day.

        Args:
            day: Trading day.

        Returns:
            ``<ledger_dir>/<YYYY-MM-DD>.jsonl``.
        """
        return self._ledger_dir / f"{day.isoformat()}.jsonl"

    def _record(self, event: str, payload: LedgerPayload) -> None:
        """Append a row to today's ledger and apply it to the in-memory state.

        The row is ``ts``, ``event``, ``live`` and then the payload keys in order
        (schemas in ``ledger_schema``; values are JSON-native, ``default=str`` is a guard).

        A failed write (disk full, permissions) does not raise: the order behind the row
        already exists, so the in-memory state must know it or the next tick sends it
        again. The row is kept and retried (`_flush`); until it is on disk ``enter`` and
        the add-on refuse new buys, because a restart would not know about it.

        Args:
            event: Ledger event name (a key of ``ledger_schema.LEDGER_PAYLOAD_SCHEMAS``).
            payload: The event's fields, built with its payload TypedDict.
        """
        row = {"ts": self._clock().isoformat(), "event": event, "live": self._live, **payload}
        self._apply(row)
        self._unwritten.append(
            (
                self._ledger_path(self._today()),
                json.dumps(row, ensure_ascii=False, default=str),
            )
        )
        self._flush()

    def _flush(self) -> bool:
        """Write the rows not yet on disk, in order, stopping at the first failure.

        Returns:
            True when every row is on disk.
        """
        while self._unwritten:
            path, line = self._unwritten[0]
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                append_jsonl_line(path, line)
            except Exception:  # manage() calls this first: a ledger error must not stop exits
                logger.exception(
                    "auto_trader: LEDGER WRITE FAILED -- kept in memory and retried, "
                    "no new entries until written; do not restart",
                    path=str(path),
                    unwritten=len(self._unwritten),
                )
                return False
            self._unwritten.pop(0)
        return True

    def _apply(self, row: dict[str, Any]) -> None:
        """Update the day state from one ledger row (unknown events are ignored).

        Args:
            row: Ledger row with at least ``event``.
        """
        s, ev = self._state, row["event"]
        if ev == "baseline":
            s.baseline = {k: int(v) for k, v in row["positions"].items()}
        elif ev in ("entry_submitted", "entry_unknown"):
            s.entries[row["ticker"]] = row
            if row.get("order_id"):
                s.open_entry_orders[row["order_id"]] = row
        elif ev in ("entry_cancelled", "entry_resolved"):
            s.open_entry_orders.pop(row["order_id"], None)
            if ev == "entry_cancelled" and int(row.get("filled", 0)) == 0:
                s.never_filled.add(row["ticker"])
        elif ev in ("exit_submitted", "exit_failed"):
            # exit_failed is tracked too so flatten() waits exit_retry_after
            # instead of re-sending a rejected sell on every tick.
            s.exits[row["ticker"]] = row
            s.exit_attempts[row["ticker"]] = s.exit_attempts.get(row["ticker"], 0) + 1
            if row.get("order_id"):
                s.open_exit_orders[row["order_id"]] = row
        elif ev == "exit_resolved":
            s.open_exit_orders.pop(row["order_id"], None)
            s.flat.add(row["ticker"])
        elif ev == "exit_cancelled":
            # Our cancel of a stale exit succeeded: a retry follows, not flat.
            s.open_exit_orders.pop(row["order_id"], None)
        elif ev in ("add_on_submitted", "add_on_failed", "add_on_dry_run"):
            s.add_ons[row["ticker"]] = row
            if row.get("order_id"):
                s.open_add_on_orders[row["order_id"]] = row
        elif ev in ("add_on_cancelled", "add_on_resolved"):
            s.open_add_on_orders.pop(row["order_id"], None)

    def _today(self) -> dt.date:
        """Return today's date from the clock.

        Returns:
            The current KST date.
        """
        return self._clock().date()

    def _ensure_day(self) -> None:
        """On a new day, reset the state and replay that day's ledger if it exists.

        Every readable row is applied, before and after a damaged one. A line that cannot
        be parsed or applied is skipped and its number kept in
        ``_DayState.unreadable_lines``: the restored state may then be missing an entry,
        fill or baseline row, so ``enter`` and the add-on refuse new buys for the rest of
        the day; exits run only where `_exits_allowed` (see `manage`).
        """
        today = self._today()
        if self._day == today:
            return
        self._state = _DayState()
        path = self._ledger_path(today)
        if path.exists():
            self._restore(path)
        self._day = today

    def _restore(self, path: Path) -> None:
        """Apply a ledger file to the fresh day state, skipping lines it cannot use.

        Args:
            path: The day's ledger file.
        """
        bad: list[int] = []
        try:
            read = read_jsonl(path, required_keys=("event",))
        except OSError:
            logger.exception("auto_trader: ledger unreadable", path=str(path))
            bad = [0]
        else:
            bad = list(read.bad_lines)
            for number, row in read.numbered_rows:
                try:
                    self._apply(row)
                except (KeyError, TypeError, ValueError, AttributeError):
                    bad.append(number)
        if bad:
            self._state.unreadable_lines = sorted(bad)
            logger.error(
                "auto_trader: LEDGER DAMAGED -- restored readable rows, no new entries today",
                path=str(path),
                count=len(bad),
                lines=self._state.unreadable_lines[:MAX_LOGGED_LINE_NUMBERS],
            )

    def _ensure_baseline(self) -> bool:
        """Record today's holdings baseline (with git sha, limits and cash) once.

        Returns:
            True when a baseline exists or was recorded; False if holdings could not be read.
        """
        if self._state.baseline is not None:
            return True
        try:
            positions = self._broker.get_positions()
        except Exception:
            logger.exception("auto_trader: baseline holdings lookup failed (no entries)")
            return False
        # Replay inputs, best effort: the baseline must never fail on them.
        cash: Decimal | None = None
        try:
            cash = self._broker.get_account().cash
        except Exception:
            logger.warning("auto_trader: baseline cash lookup failed (recorded as null)")
        self._record(
            "baseline",
            BaselinePayload(
                positions={p.ticker: int(p.quantity) for p in positions if p.quantity > 0},
                git_sha=_git_sha(),
                limits=limits_to_strings(self._limits),
                cash=None if cash is None else str(cash),
            ),
        )
        return True

    # -- entries ---------------------------------------------------------------

    async def enter(self, signal: TradingSignal) -> None:
        """Try to enter 1 share of a BUY signal at the ask through ``execute_trade``.

        Skips (logged as ``auto_trader: entry skipped``) outside the entry window, on a
        repeat ticker, at the daily or concurrent caps, on a user-held ticker, with no ask,
        over the notional cap, without deposit cash, or when the day's ledger had lines that
        could not be restored (`_ensure_day`). When not live, records ``entry_dry_run``
        instead of ordering. ``execute_trade`` outcomes are recorded, never raised:
        ``entry_refused`` (``ValueError``), ``entry_read_failed`` (``PreOrderReadError``,
        no order sent, ticker not blocked) or ``entry_unknown`` (any other error, ticker blocked).

        Args:
            signal: The entry signal.

        Raises:
            AssertionError: If the baseline is missing after ``_ensure_baseline`` succeeded.
        """
        self._ensure_day()
        ticker = signal.ticker.value
        now = self._clock()
        lim = self._limits

        def skip(reason: str) -> None:
            """Log an entry skip.

            Args:
                reason: Why the entry was skipped.
            """
            logger.info("auto_trader: entry skipped", ticker=ticker, reason=reason)

        if signal.direction != SignalDirection.BUY:
            return skip("not a BUY signal")
        if self._state.unreadable_lines:
            return skip("ledger damaged (unreadable lines) -- no new entries today")
        if not self._flush():
            return skip("ledger not writable -- no new entries")
        if not (lim.entry_start <= now.time() < lim.entry_end):
            return skip("outside entry window")
        if ticker in self._state.entries:
            return skip("already entered today")
        if len(self._state.entries) >= lim.max_entries_per_day:
            return skip("daily entry cap reached")
        if not self._ensure_baseline():
            return skip("no baseline holdings")
        if self._unwritten:  # the baseline row itself could not be written
            return skip("ledger not writable -- no new entries")
        assert self._state.baseline is not None
        if self._state.baseline.get(ticker, 0) > 0:
            return skip("user already holds this ticker")
        open_count = self._open_position_count()
        if open_count is None:
            return skip("positions lookup failed")
        if open_count >= lim.max_open_positions:
            return skip("concurrent position cap reached")

        try:
            quote = self._broker.get_quote(ticker)
        except Exception:
            logger.exception("auto_trader: quote failed", ticker=ticker)
            return None
        if quote.ask <= 0:
            return skip("no ask (upper limit or empty book)")
        if quote.ask > lim.max_order_notional:
            return skip(f"1 share at {quote.ask} exceeds notional cap")

        # Kiwoom's orderable amount includes margin (13M vs a 1.1M deposit on
        # 2026-09-13), so an order can go through on credit (미수). Require
        # deposit cash for it, net of what today's own entries already use.
        try:
            cash = self._broker.get_account().cash
        except Exception:
            logger.exception("auto_trader: account lookup failed", ticker=ticker)
            return None
        committed = self._committed()
        if cash - committed < quote.ask * _CASH_BUFFER:
            return skip(f"insufficient deposit cash ({cash} - {committed} committed)")

        if not self._live:
            logger.info("auto_trader: DRY RUN would buy", ticker=ticker, limit=str(quote.ask))
            self._record(
                "entry_dry_run",
                EntryDryRunPayload(ticker=ticker, limit=str(quote.ask), signal_id=str(signal.id)),
            )
            return None

        from daytrade_it.interfaces.mcp.tools import MCPToolContext, execute_trade  # noqa: PLC0415

        self._signals.put(signal)
        MCPToolContext.set_instance(
            MCPToolContext(
                signal_repository=self._signals,
                broker=self._broker,
                risk_manager=RiskManager(
                    # check_total_exposure allows max_position_value * 10.
                    RiskConfig(max_position_value=self._limits.max_trader_exposure / _EXPOSURE_MULT)
                ),
            )
        )
        try:
            result = await execute_trade(
                signal_id=str(signal.id), order_type="LIMIT", limit_price=float(quote.ask)
            )
        except ValueError as exc:
            # Pre-order refusals: kill switch, price band, holdings, risk gate.
            logger.warning("auto_trader: entry refused", ticker=ticker, reason=str(exc))
            self._record("entry_refused", EntryRefusedPayload(ticker=ticker, reason=str(exc)))
            return None
        except PreOrderReadError as exc:
            # A broker read before `place_order` failed: no order was sent. Not marked
            # entered (no order can be live, nothing counts toward the caps), and this
            # signal is not retried -- its no-chase check and ask are already stale. A
            # later signal for the ticker may enter after its own no-chase and pre-order
            # checks.
            logger.warning(
                "auto_trader: entry pre-order read failed", ticker=ticker, error=str(exc)
            )
            self._record(
                "entry_read_failed",
                EntryReadFailedPayload(ticker=ticker, error=str(exc), signal_id=str(signal.id)),
            )
            return None
        except Exception as exc:
            # Could be a broker rejection or a failure after submission --
            # never retry this ticker today.
            logger.exception("auto_trader: entry outcome unknown", ticker=ticker)
            self._record(
                "entry_unknown",
                EntryUnknownPayload(ticker=ticker, error=str(exc), signal_id=str(signal.id)),
            )
            return None

        self._record(
            "entry_submitted",
            EntrySubmittedPayload(
                ticker=ticker,
                order_id=result.broker_order_id,
                limit=str(quote.ask),
                quantity=result.quantity,
                signal_id=str(signal.id),
            ),
        )
        logger.info(
            "auto_trader: ENTRY SUBMITTED",
            ticker=ticker,
            order_id=result.broker_order_id,
            limit=str(quote.ask),
        )
        return None

    def _committed(self) -> Decimal:
        """Limit value of today's entries and add-ons not yet exited.

        An entry cancelled unfilled bought nothing, so it holds no cash.

        Returns:
            Committed KRW.
        """
        s = self._state
        rows = [*s.entries.items(), *s.add_ons.items()]
        return sum(
            (
                Decimal(row["limit"])
                for t, row in rows
                if t not in s.exits and t not in s.never_filled and row.get("limit")
            ),
            Decimal(0),
        )

    def _open_position_count(self) -> int | None:
        """Pending entry orders plus shares the trader holds above baseline.

        An entry that was cancelled unfilled frees its slot, and so does a
        `flat` ticker (exit resolved): a holding there may be another party's
        (A-02). None if the account can't be read (the caller then refuses to
        enter).

        Returns:
            Number of tickers with a pending entry or a holding above baseline, or None.
        """
        try:
            held = {p.ticker: int(p.quantity) for p in self._broker.get_positions()}
        except Exception:
            logger.exception("auto_trader: positions lookup failed")
            return None
        s = self._state
        baseline = s.baseline or {}
        pending = {row["ticker"] for row in s.open_entry_orders.values()}
        holding = {
            t for t in s.entries if t not in s.flat and held.get(t, 0) - baseline.get(t, 0) > 0
        }
        return len(pending | holding)

    # -- management ------------------------------------------------------------

    def manage(self) -> None:
        """Cancel stale entry orders; flatten from `flatten_at`. Call every tick.

        On a damaged-ledger day it also reports, throttled, what the ledger cannot account
        for (`_report_damaged_day`), and runs exits only if `_exits_allowed`.
        """
        self._ensure_day()
        self._flush()
        now = self._clock()
        self._poll_fills(now)
        for order_id, row in list(self._state.open_entry_orders.items()):
            submitted = dt.datetime.fromisoformat(row["ts"])
            if now - submitted >= self._limits.entry_order_ttl:
                self._cancel_entry(order_id, row["ticker"], reason="ttl")
        for order_id, row in list(self._state.open_add_on_orders.items()):
            if now - dt.datetime.fromisoformat(row["ts"]) >= self._limits.entry_order_ttl:
                self._cancel_add_on(order_id, row["ticker"], reason="ttl")
        if self._state.unreadable_lines:
            self._report_damaged_day(now)
        if now.time() >= self._limits.flatten_at:
            self.flatten()
        elif self._exits_allowed():
            self._early_exits(now)

    # -- damaged ledger (#19) -----------------------------------------------------

    def _exits_allowed(self) -> bool:
        """Whether sells may be sent today.

        Always on an intact ledger. On a damaged one a lost ``exit_submitted`` /
        ``exit_resolved`` / ``fill`` row means the trader cannot tell its own share from
        one another program (scalp-it, the user) holds on the same account, so selling
        could sell theirs (A-02). Exits then run only when the broker's positions are this
        process's alone (``positions_exclusive``: the in-process paper book).

        Returns:
            True when exits may run.
        """
        if not self._state.unreadable_lines:
            return True
        return bool(getattr(self._broker, "positions_exclusive", False))

    def _untracked(self, above: Mapping[str, int]) -> dict[str, int]:
        """Holdings above baseline in tickers the restored ledger has no entry for.

        On a damaged day these may be an entry whose ``entry_submitted`` row was lost and
        that filled later: it is in no open-order list (no TTL cancel) and not in
        ``entries`` (never sold), so it is only ever reported, never traded.

        Args:
            above: Shares held above baseline, per ticker.

        Returns:
            Ticker -> shares not explained by any restored entry.
        """
        return {t: q for t, q in above.items() if t not in self._state.entries}

    def _log_damage(self, above: Mapping[str, int]) -> None:
        """Log at ERROR what a damaged ledger leaves unaccounted for or unsold.

        Args:
            above: Shares held above baseline, per ticker.
        """
        untracked = self._untracked(above)
        if untracked:
            logger.error(
                "auto_trader: LEDGER DAMAGED -- held above baseline with no restored entry "
                "(not sold; check the account by hand)",
                positions=untracked,
                baseline_restored=self._state.baseline is not None,
                unreadable_lines=self._state.unreadable_lines[:MAX_LOGGED_LINE_NUMBERS],
            )
        if not self._exits_allowed():
            own = self._own_from(above)
            if own:
                logger.error(
                    "auto_trader: LEDGER DAMAGED -- exits suspended on a shared account "
                    "(not sold; check the account by hand)",
                    positions=own,
                )

    def _report_damaged_day(self, now: dt.datetime) -> None:
        """Run `_log_damage` at most once per `_DAMAGED_REPORT_EVERY`.

        Args:
            now: Current time.
        """
        last = self._last_damage_report
        if last is not None and now - last < _DAMAGED_REPORT_EVERY:
            return
        self._last_damage_report = now
        above = self._above_baseline()
        if above is not None:
            self._log_damage(above)

    # -- fills -----------------------------------------------------------------

    def _poll_fills(self, now: dt.datetime) -> None:
        """Record `fill` for open orders the broker reports done with a price.

        Observation only -- no order is sent or cancelled here. One status call
        per open order per `exit_check_every` (the same budget as the chart
        checks; Kiwoom's status is one ka10075 call).

        Args:
            now: Current time.
        """
        s = self._state
        todo = [
            *((oid, row, "entry") for oid, row in s.open_entry_orders.items()),
            *((oid, row, "add_on") for oid, row in s.open_add_on_orders.items()),
            *((oid, row, "exit") for oid, row in s.open_exit_orders.items()),
        ]
        for order_id, row, role in todo:
            last = self._last_fill_check.get(order_id)
            if last is not None and now - last < self._limits.exit_check_every:
                continue
            self._last_fill_check[order_id] = now
            ticker = row["ticker"]
            try:
                status = self._broker.get_order_status(order_id)
            except OrderNotFoundError:
                # Entries and add-ons: the TTL path (`_cancel_entry`,
                # `_cancel_add_on`) owns "not found".
                if role == "exit":
                    self._record(
                        "exit_resolved",
                        OrderResolvedPayload(order_id=order_id, ticker=ticker, reason="gone"),
                    )
                continue
            except Exception:
                # A failed lookup (rate limit on the shared app key, network)
                # says nothing about the order: resolving an exit on it would
                # stop selling our share for the day (A-02). Retried after
                # `exit_check_every`; nothing is sent from here.
                logger.warning(
                    "auto_trader: order status lookup failed (retried)",
                    order_id=order_id,
                    ticker=ticker,
                    role=role,
                    exc_info=True,
                )
                continue
            if self._record_fill_if_done(order_id, ticker, role, status):
                reason = "filled" if status.filled_quantity > 0 else "gone"
                self._record(
                    f"{role}_resolved",
                    OrderResolvedPayload(order_id=order_id, ticker=ticker, reason=reason),
                )

    def _record_fill_if_done(
        self, order_id: str, ticker: str, role: str, status: OrderStatus
    ) -> bool:
        """True when nothing is left to fill; writes `fill` if the broker gave a price.

        Args:
            order_id: Broker order id.
            ticker: Six-digit KRX code.
            role: ``"entry"``, ``"add_on"`` or ``"exit"`` (exit fills are SELL).
            status: The broker's order status.

        Returns:
            Whether the order has no remaining quantity.
        """
        if status.remaining_quantity > 0:
            return False
        if status.filled_quantity > 0 and status.filled_avg_price is not None:
            self._record(
                "fill",
                FillPayload(
                    ticker=ticker,
                    order_id=order_id,
                    side="SELL" if role == "exit" else "BUY",
                    quantity=int(status.filled_quantity),
                    avg_price=str(status.filled_avg_price),
                    role=role,
                ),
            )
        return True

    def _early_exits(self, now: dt.datetime) -> None:
        """VWAP-break exits before `flatten_at`; re-price unfilled early sells.

        Also runs the stall and break-even exits and, when no exit fires, the add-on check.

        Args:
            now: Current time.
        """
        lim = self._limits
        rules_on = (
            lim.vwap_exit_gap is not None
            or lim.breakeven_after_gain is not None
            or lim.stall_exit_min_gain is not None
        )
        if not rules_on or not self._state.entries:
            return
        own = self._own_holdings()
        if not own:
            return
        for ticker, qty in own.items():
            if ticker in self._state.exits:
                self._exit_or_retry(ticker, qty, now)
                continue
            last = self._last_exit_check.get(ticker)
            if last is not None and now - last < lim.exit_check_every:
                continue
            self._last_exit_check[ticker] = now
            entry_row = self._state.entries[ticker]
            entry_limit = entry_row.get("limit")
            entered_at = _entry_time(entry_row)
            if not entry_limit:
                continue
            try:
                bars = self._broker.get_minute_bars(ticker)
            except NotImplementedError:
                return
            except Exception:
                logger.exception("auto_trader: minute bars failed", ticker=ticker)
                continue
            entry_px = Decimal(entry_limit)
            hit, close, vwap = (False, None, None)
            reason = ""
            if lim.vwap_exit_gap is not None:
                hit, close, vwap = vwap_exit_hit(
                    bars, entry_px, now, lim.vwap_exit_gap, lim.vwap_exit_min_gain
                )
                reason = "vwap_break" if hit else ""
            # 주춤 익절이 본절보다 먼저다: 아직 이익일 때 나가는 쪽이 낫다.
            # 둘 다 진입 시각을 받는다 -- 진입 전 고점을 자기 고점으로 세면
            # 오전에 오른 종목을 오후에 산 순간 곧바로 매도가 나간다.
            if not hit and lim.stall_exit_min_gain is not None and entered_at is not None:
                hit, gain = stall_exit_hit(
                    bars,
                    entry_px,
                    now,
                    lim.stall_exit_min_gain,
                    lim.stall_exit_minutes,
                    entered_at,
                )
                if hit:
                    reason, close = "stall", gain
            if not hit and lim.breakeven_after_gain is not None and entered_at is not None:
                hit, peak_gain, close = breakeven_stop_hit(
                    bars,
                    entry_px,
                    now,
                    lim.breakeven_after_gain,
                    lim.breakeven_buffer,
                    entered_at,
                )
                if hit:
                    reason, vwap = "breakeven", peak_gain
            if not hit:
                if (
                    lim.add_on_min_gain is not None
                    and ticker not in self._state.add_ons
                    and now.time() < lim.entry_end
                    and add_on_hit(bars, Decimal(entry_limit), now, lim.add_on_min_gain)
                ):
                    self._add_on(ticker, bars)
                continue
            if hit:
                self._record(
                    "exit_signal",
                    ExitSignalPayload(
                        ticker=ticker,
                        reason=reason,
                        close=str(close),
                        vwap=str(vwap),
                    ),
                )
                logger.info(
                    "auto_trader: EARLY EXIT",
                    ticker=ticker,
                    reason=reason,
                    close=str(close),
                    vwap=str(vwap),
                )
                self._cancel_pending_add_ons(ticker, reason="exit")
                qty = self._own_holdings_for(ticker) or qty
                self._sell(ticker, qty)

    def _add_on(self, ticker: str, bars: list[MinuteBar]) -> None:
        """One more share of a held ticker (pyramiding), with entry safeguards rebuilt.

        Args:
            ticker: Six-digit KRX code already held by the trader.
            bars: The day's 1-minute bars; the last close anchors the price band.
        """
        lim = self._limits

        def skip(reason: str) -> None:
            """Log an add-on skip.

            Args:
                reason: Why the add-on was skipped.
            """
            logger.info("auto_trader: add-on skipped", ticker=ticker, reason=reason)

        if _kill_switch_on():
            return skip("kill switch")
        if self._state.unreadable_lines:
            return skip("ledger damaged (unreadable lines) -- no add-ons today")
        if self._unwritten:
            return skip("ledger not writable -- no add-ons")
        try:
            quote = self._broker.get_quote(ticker)
            cash = self._broker.get_account().cash
        except Exception:
            logger.exception("auto_trader: add-on quote/account failed", ticker=ticker)
            return None
        last_close = bars[-1].close
        if quote.ask <= 0 or last_close <= 0:
            return skip("no ask")
        if abs(quote.ask / last_close - 1) > lim.add_on_price_band:
            return skip(f"ask {quote.ask} outside band vs last close {last_close}")
        committed = self._committed()
        if committed + quote.ask > lim.max_trader_exposure:
            return skip(f"exposure cap ({committed} + {quote.ask} > {lim.max_trader_exposure})")
        if cash - committed < quote.ask * _CASH_BUFFER:
            return skip(f"insufficient deposit cash ({cash} - {committed} committed)")
        try:
            blocked = _disclosure_blocks(ticker)
        except Exception:
            logger.exception("auto_trader: add-on disclosure check failed", ticker=ticker)
            blocked = True
        if blocked:
            return skip("DART hard disclosure or data unavailable")
        if not self._live:
            self._record(
                "add_on_dry_run",
                AddOnDryRunPayload(ticker=ticker, limit=str(quote.ask)),
            )
            return None
        try:
            result = self._broker.place_order(
                Order(
                    ticker=ticker,
                    quantity=_ADD_ON_QUANTITY,
                    side=OrderSide.BUY,
                    order_type=OrderType.LIMIT,
                    limit_price=quote.ask,
                )
            )
        except Exception as exc:
            logger.exception("auto_trader: ADD-ON ORDER FAILED", ticker=ticker)
            self._record(
                "add_on_failed",
                AddOnFailedPayload(ticker=ticker, error=str(exc)),
            )
            return None
        self._record(
            "add_on_submitted",
            AddOnSubmittedPayload(ticker=ticker, order_id=result.order_id, limit=str(quote.ask)),
        )
        logger.info("auto_trader: ADD-ON SUBMITTED", ticker=ticker, limit=str(quote.ask))
        return None

    def _cancel_add_on(self, order_id: str, ticker: str, *, reason: str) -> None:
        """Resolve a finished add-on order, or cancel a resting one.

        Args:
            order_id: Broker order id.
            ticker: Six-digit KRX code.
            reason: Why it is cancelled (recorded in the ledger).
        """
        try:
            status = self._broker.get_order_status(order_id)
        except OrderNotFoundError:
            self._record(
                "add_on_resolved",
                OrderResolvedPayload(order_id=order_id, ticker=ticker, reason=reason),
            )
            return
        except Exception:
            # Failed lookup: the order may still rest. Keep it open; the next
            # tick looks again (no cancel or order is sent on a guess).
            logger.warning(
                "auto_trader: add-on status lookup failed (retried next tick)",
                order_id=order_id,
                ticker=ticker,
                exc_info=True,
            )
            return
        if self._record_fill_if_done(order_id, ticker, "add_on", status):
            self._record(
                "add_on_resolved",
                OrderResolvedPayload(order_id=order_id, ticker=ticker, reason=reason),
            )
            return
        try:
            cancelled = self._broker.cancel_order(order_id)
        except Exception:
            logger.exception("auto_trader: add-on cancel failed", order_id=order_id, ticker=ticker)
            return
        if cancelled:
            self._record(
                "add_on_cancelled",
                AddOnCancelledPayload(order_id=order_id, ticker=ticker, reason=reason),
            )

    def _cancel_pending_add_ons(self, ticker: str | None, *, reason: str) -> None:
        """Cancel open add-on orders of one ticker, or of all tickers.

        Args:
            ticker: Six-digit KRX code, or None for every ticker.
            reason: Why they are cancelled (recorded in the ledger).
        """
        for order_id, row in list(self._state.open_add_on_orders.items()):
            if ticker is None or row["ticker"] == ticker:
                self._cancel_add_on(order_id, row["ticker"], reason=reason)

    def _own_holdings_for(self, ticker: str) -> int | None:
        """Shares of one ticker the trader holds.

        Args:
            ticker: Six-digit KRX code.

        Returns:
            The trader's shares, or None if positions are unreadable or it holds none.
        """
        own = self._own_holdings()
        return None if own is None else own.get(ticker)

    def _cancel_entry(self, order_id: str, ticker: str, *, reason: str) -> None:
        """Resolve a finished entry order, or cancel a resting one.

        Args:
            order_id: Broker order id.
            ticker: Six-digit KRX code.
            reason: Why it is cancelled (recorded in the ledger).
        """
        try:
            status = self._broker.get_order_status(order_id)
        except OrderNotFoundError:
            # Not in the unfilled list: filled or already gone. Positions
            # are the truth for whether shares exist (N-3).
            self._record(
                "entry_resolved",
                OrderResolvedPayload(order_id=order_id, ticker=ticker, reason=reason),
            )
            return
        except Exception:
            # Failed lookup: the order may still rest. Keep it open so the
            # next tick looks again and cancels it then.
            logger.warning(
                "auto_trader: entry status lookup failed (retried next tick)",
                order_id=order_id,
                ticker=ticker,
                exc_info=True,
            )
            return
        if self._record_fill_if_done(order_id, ticker, "entry", status):
            self._record(
                "entry_resolved",
                OrderResolvedPayload(order_id=order_id, ticker=ticker, reason=reason),
            )
            return
        try:
            cancelled = self._broker.cancel_order(order_id)
        except Exception:
            logger.exception("auto_trader: cancel failed", order_id=order_id, ticker=ticker)
            return
        if cancelled:
            self._record(
                "entry_cancelled",
                EntryCancelledPayload(
                    order_id=order_id,
                    ticker=ticker,
                    reason=reason,
                    filled=int(status.filled_quantity),
                ),
            )
        else:
            logger.error("auto_trader: cancel refused by broker", order_id=order_id, ticker=ticker)

    def _above_baseline(self) -> dict[str, int] | None:
        """Shares held above the day's baseline, per ticker; None if unreadable.

        Returns:
            Ticker -> positive share count above baseline, or None.
        """
        try:
            held = {p.ticker: int(p.quantity) for p in self._broker.get_positions()}
        except Exception:
            logger.exception("auto_trader: positions lookup failed")
            return None
        baseline = self._state.baseline or {}
        above = {t: q - baseline.get(t, 0) for t, q in held.items()}
        return {t: q for t, q in above.items() if q > 0}

    def _own_from(self, above: Mapping[str, int]) -> dict[str, int]:
        """The part of `above` that is the trader's to sell.

        Skips tickers never filled and tickers already `flat` (exit resolved):
        a holding there may be another party's on the shared account (A-02).

        Args:
            above: Shares held above baseline, per ticker.

        Returns:
            Ticker -> shares to sell, capped at 1 (2 after an add-on).
        """
        s = self._state
        own: dict[str, int] = {}
        for ticker in s.entries:
            if ticker in s.never_filled or ticker in s.flat:
                continue
            cap = _SHARES_AFTER_ADD_ON if ticker in s.add_ons else _SHARES_PER_ENTRY
            qty = min(above.get(ticker, 0), cap)
            if qty > 0:
                own[ticker] = qty
        return own

    def _own_holdings(self) -> dict[str, int] | None:
        """Shares the trader bought today and still holds; None if unreadable.

        With no entry today (and an intact ledger) the answer is ``{}`` without a positions
        lookup: `_own_from` only counts restored entries, and the poller calls this every
        tick (#26, one Kiwoom kt00018 call per 30 s on the shared app key). A pending or
        unknown entry is in ``entries`` and so still reads positions; so does a damaged
        ledger day, whose entries may be incomplete.

        Returns:
            Ticker -> shares, or None.
        """
        if not self._state.entries and not self._state.unreadable_lines:
            self.last_held = frozenset()
            return {}
        above = self._above_baseline()
        if above is None:
            return None
        own = self._own_from(above)
        self.last_held = frozenset(own)
        return own

    def report_leftovers(self) -> dict[str, int] | None:
        """Call at shutdown: record and loudly log any share still held.

        On a damaged-ledger day it also logs, at ERROR, holdings above baseline that no
        restored entry explains (a lost entry that filled) -- even when no entry was
        restored at all.

        Returns:
            Ticker -> shares the trader still holds (empty when nothing was entered today),
            or None if positions are unreadable.
        """
        self._ensure_day()
        damaged = bool(self._state.unreadable_lines)
        if not self._state.entries and not damaged:
            return {}
        above = self._above_baseline()
        if above is None:
            return None
        if damaged:
            self._log_damage(above)
        own = self._own_from(above)
        if own:
            logger.error("auto_trader: POSITIONS LEFT OPEN AT SHUTDOWN", positions=own)
            self._record(
                "overnight_positions",
                OvernightPositionsPayload(positions=own),
            )
        unverified = {t: q for t, q in above.items() if t in self._state.flat}
        if unverified:
            # Either another party bought after our exit, or our exit order
            # left the unfilled list without filling (e.g. cancelled outside
            # this process). Not sold either way -- check the account by hand.
            logger.warning(
                "auto_trader: held above baseline in tickers whose exit resolved (not sold)",
                positions=unverified,
            )
        return own

    def flatten(self) -> None:
        """Sell what the trader bought today (never the user's baseline shares).

        Resting entry and add-on orders are cancelled first. On a damaged-ledger day on a
        shared account (`_exits_allowed` False) nothing is sold; `manage` and
        `report_leftovers` log what is left.
        """
        self._ensure_day()
        if not self._state.entries:
            return
        for order_id, row in list(self._state.open_entry_orders.items()):
            self._cancel_entry(order_id, row["ticker"], reason="flatten")
        self._cancel_pending_add_ons(None, reason="flatten")
        if not self._exits_allowed():
            return

        own_holdings = self._own_holdings()
        if own_holdings is None:
            return

        now = self._clock()
        for ticker, own in own_holdings.items():
            self._exit_or_retry(ticker, own, now)

    def _exit_or_retry(self, ticker: str, quantity: int, now: dt.datetime) -> None:
        """Sell, or re-price a sell still unfilled after `exit_retry_after`.

        Args:
            ticker: Six-digit KRX code.
            quantity: Shares to sell.
            now: Current time.
        """
        prior = self._state.exits.get(ticker)
        if prior is not None:
            if now - dt.datetime.fromisoformat(prior["ts"]) < self._limits.exit_retry_after:
                return
            order_id = prior.get("order_id")
            # Only an order still open needs cancelling; one we already
            # cancelled (`exit_cancelled`, then the re-sell failed) does not.
            if (
                order_id
                and order_id in self._state.open_exit_orders
                and not self._cancel_exit(order_id, ticker)
            ):
                return
        self._sell(ticker, quantity)

    def _cancel_exit(self, order_id: str, ticker: str) -> bool:
        """Cancel a stale exit before re-pricing; True only if the broker confirmed.

        `KiwoomBroker.cancel_order` returns False (never raises) when it cannot
        cancel, including when the order is no longer in the unfilled list
        (e.g. it just filled). Selling again then could sell a share that is
        not the trader's (A-08), so a refused cancel sends nothing this tick:
        the order's status is polled on the next tick, which resolves it if
        gone.

        Args:
            order_id: Broker order id of the stale exit.
            ticker: Six-digit KRX code.

        Returns:
            True only when the broker confirmed the cancel.
        """
        try:
            cancelled = self._broker.cancel_order(order_id)
        except Exception:
            logger.exception("auto_trader: stale exit cancel failed", ticker=ticker)
            cancelled = False
        if not cancelled:
            logger.error(
                "auto_trader: stale exit cancel refused -- no re-sell this tick",
                order_id=order_id,
                ticker=ticker,
            )
            self._last_fill_check.pop(order_id, None)
            return False
        self._record(
            "exit_cancelled",
            ExitCancelledPayload(order_id=order_id, ticker=ticker),
        )
        return True

    def _sell(self, ticker: str, quantity: int) -> None:
        """Send a LIMIT sell below the bid, discounted more on each retry (capped).

        Records ``exit_dry_run`` when not live; broker errors are logged and recorded.

        Args:
            ticker: Six-digit KRX code.
            quantity: Shares to sell.
        """
        try:
            quote = self._broker.get_quote(ticker)
        except Exception:
            logger.exception("auto_trader: exit quote failed", ticker=ticker)
            return
        if quote.bid <= 0:
            logger.error("auto_trader: NO BID -- cannot exit (lower limit?)", ticker=ticker)
            return
        attempt = self._state.exit_attempts.get(ticker, 0)
        discount = min(self._limits.exit_discount_step * attempt, self._limits.exit_discount_cap)
        limit = quote.bid * (1 - discount)
        if not self._live:
            self._record(
                "exit_dry_run",
                ExitDryRunPayload(
                    ticker=ticker, quantity=quantity, limit=str(limit), attempt=attempt
                ),
            )
            return
        try:
            result = self._broker.place_order(
                Order(
                    ticker=ticker,
                    quantity=Decimal(quantity),
                    side=OrderSide.SELL,
                    order_type=OrderType.LIMIT,
                    limit_price=limit,
                )
            )
        except Exception as exc:
            logger.exception("auto_trader: EXIT ORDER FAILED", ticker=ticker)
            self._record(
                "exit_failed",
                ExitFailedPayload(ticker=ticker, error=str(exc), attempt=attempt),
            )
            return
        self._record(
            "exit_submitted",
            ExitSubmittedPayload(
                ticker=ticker,
                order_id=result.order_id,
                quantity=quantity,
                limit=str(limit),
                attempt=attempt,
            ),
        )
        logger.info("auto_trader: EXIT SUBMITTED", ticker=ticker, limit=str(limit), attempt=attempt)
