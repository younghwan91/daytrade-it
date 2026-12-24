"""Lifecycle and invariants of Trade, Position, TradingSignal and NewsArticle entities."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from daytrade_it.domain.entities import (
    NewsArticle,
    Position,
    SignalDirection,
    SignalSource,
    Trade,
    TradeStatus,
    TradingSignal,
)
from daytrade_it.domain.value_objects import Confidence, Sentiment, Ticker

T0 = datetime(2026, 10, 13, 0, 30, tzinfo=UTC)


def _trade(**kw: object) -> Trade:
    base: dict[str, object] = {
        "ticker": Ticker(value="005930"),
        "direction": SignalDirection.BUY,
        "quantity": Decimal("10"),
    }
    return Trade(**{**base, **kw})


def _position(**kw: object) -> Position:
    base: dict[str, object] = {
        "ticker": Ticker(value="005930"),
        "quantity": Decimal("10"),
        "average_price": Decimal("100"),
        "opened_at": T0,
    }
    return Position(**{**base, **kw})


# --- Trade ------------------------------------------------------------------


def test_trade_defaults_to_pending_with_no_notional() -> None:
    trade = _trade()
    assert trade.status == TradeStatus.PENDING
    assert trade.is_pending
    assert trade.notional_value is None
    assert trade.return_pct is None
    assert trade.version == 1


@pytest.mark.parametrize(
    "kw",
    [
        {"quantity": Decimal("0")},
        {"quantity": Decimal("-1")},
        {"fees": Decimal("-0.01")},
        {"entry_price": Decimal("0")},
        {"status": TradeStatus.FILLED},  # filled without entry_price
        {"exit_price": Decimal("110")},  # exit without entry
        {"entry_price": Decimal("100"), "pnl": Decimal("5")},  # pnl without exit
        {"direction": "HOLD"},
        {"version": 0},
    ],
)
def test_trade_rejects_invalid_state(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _trade(**kw)


def test_trade_direction_string_is_coerced() -> None:
    assert _trade(direction="SELL").direction == SignalDirection.SELL


def test_fill_then_close_long_trade_computes_pnl_net_of_fees() -> None:
    trade = _trade()
    filled_at = T0 + timedelta(minutes=1)
    trade.fill(Decimal("100"), filled_at=filled_at)
    assert trade.status == TradeStatus.FILLED
    assert trade.filled_at == filled_at
    assert trade.is_open
    assert trade.notional_value == Decimal("1000")

    closed_at = T0 + timedelta(hours=5)
    trade.close(Decimal("110"), fees=Decimal("5"), closed_at=closed_at)
    assert trade.pnl == Decimal("95")
    assert trade.fees == Decimal("5")
    assert trade.closed_at == closed_at
    assert trade.is_closed
    assert not trade.is_open
    assert trade.return_pct == Decimal("9.5")
    assert trade.version == 2


def test_close_short_trade_profits_when_price_falls() -> None:
    trade = _trade(direction=SignalDirection.SELL)
    trade.fill(Decimal("100"), filled_at=T0)
    trade.close(Decimal("90"), closed_at=T0)
    assert trade.pnl == Decimal("100")


def test_close_losing_long_trade_has_negative_pnl() -> None:
    trade = _trade()
    trade.fill(Decimal("100"), filled_at=T0)
    trade.close(Decimal("95"), fees=Decimal("1"), closed_at=T0)
    assert trade.pnl == Decimal("-51")
    assert trade.return_pct is not None
    assert trade.return_pct < 0


def test_close_without_entry_price_raises() -> None:
    with pytest.raises(ValueError, match="without entry_price"):
        _trade().close(Decimal("110"))


def test_cancel_only_from_pending() -> None:
    trade = _trade()
    trade.cancel()
    assert trade.is_cancelled
    with pytest.raises(ValueError, match="pending"):
        trade.cancel()

    filled = _trade()
    filled.fill(Decimal("100"), filled_at=T0)
    with pytest.raises(ValueError, match="pending"):
        filled.cancel()


def test_entity_equality_is_by_id() -> None:
    a = _trade()
    b = _trade()
    assert a != b
    assert a == _trade(id=a.id)
    assert hash(a) == hash(_trade(id=a.id))
    assert a != "not an entity"


def test_bump_version_increments_and_returns_self() -> None:
    trade = _trade()
    assert trade.bump_version() is trade
    assert trade.version == 2


# --- Position ---------------------------------------------------------------


def test_position_rejects_zero_quantity_and_non_positive_prices() -> None:
    with pytest.raises(ValidationError):
        _position(quantity=Decimal("0"))
    with pytest.raises(ValidationError):
        _position(average_price=Decimal("0"))
    with pytest.raises(ValidationError):
        _position(current_price=Decimal("-1"))


def test_position_without_current_price_has_no_market_metrics() -> None:
    pos = _position()
    assert pos.unrealized_pnl is None
    assert pos.market_value is None
    assert pos.return_pct is None
    assert pos.cost_basis == Decimal("1000")


def test_short_position_pnl_and_metrics() -> None:
    pos = _position(quantity=Decimal("-10"), current_price=Decimal("90"))
    assert pos.is_short
    assert not pos.is_long
    assert pos.unrealized_pnl == Decimal("100")
    assert pos.market_value == Decimal("900")
    assert pos.cost_basis == Decimal("1000")
    assert pos.return_pct == Decimal("10")
    assert str(pos) == "Position(SHORT 10 005930)"


def test_explicit_unrealized_pnl_is_not_recomputed() -> None:
    pos = _position(current_price=Decimal("110"), unrealized_pnl=Decimal("7"))
    assert pos.unrealized_pnl == Decimal("7")


def test_update_price_recomputes_pnl() -> None:
    pos = _position()
    pos.update_price(Decimal("105"))
    assert pos.current_price == Decimal("105")
    assert pos.unrealized_pnl == Decimal("50")


def test_add_to_position_averages_price_and_bumps_version() -> None:
    pos = _position(current_price=Decimal("110"))
    pos.add_to_position(Decimal("10"), Decimal("110"))
    assert pos.quantity == Decimal("20")
    assert pos.average_price == Decimal("105")
    assert pos.unrealized_pnl == Decimal("100")
    assert pos.version == 2


def test_add_to_position_rejects_zero_and_opposite_direction() -> None:
    pos = _position()
    with pytest.raises(ValueError, match="non-zero"):
        pos.add_to_position(Decimal("0"), Decimal("100"))
    with pytest.raises(ValueError, match="reduce_position"):
        pos.add_to_position(Decimal("-1"), Decimal("100"))
    short = _position(quantity=Decimal("-5"))
    with pytest.raises(ValueError, match="reduce_position"):
        short.add_to_position(Decimal("1"), Decimal("100"))


def test_partial_reduce_of_long_returns_realized_pnl() -> None:
    pos = _position(current_price=Decimal("110"))
    realized = pos.reduce_position(Decimal("4"))
    assert realized == Decimal("40")
    assert pos.quantity == Decimal("6")
    assert pos.unrealized_pnl == Decimal("60")
    assert pos.version == 2


def test_partial_reduce_of_short_returns_realized_pnl() -> None:
    pos = _position(quantity=Decimal("-10"), current_price=Decimal("90"))
    realized = pos.reduce_position(Decimal("4"))
    assert realized == Decimal("40")
    assert pos.quantity == Decimal("-6")
    assert pos.unrealized_pnl == Decimal("60")


def test_reduce_without_current_price_realizes_nothing() -> None:
    pos = _position()
    assert pos.reduce_position(Decimal("3")) == Decimal("0")
    assert pos.quantity == Decimal("7")


@pytest.mark.parametrize(
    ("qty", "match"),
    [
        (Decimal("0"), "positive"),
        (Decimal("-1"), "positive"),
        (Decimal("11"), "more than position size"),
    ],
)
def test_reduce_position_rejects_bad_quantities(qty: Decimal, match: str) -> None:
    pos = _position(current_price=Decimal("110"))
    with pytest.raises(ValueError, match=match):
        pos.reduce_position(qty)
    assert pos.quantity == Decimal("10")


# --- TradingSignal ----------------------------------------------------------


def _signal(**kw: object) -> TradingSignal:
    base: dict[str, object] = {
        "ticker": Ticker(value="005930"),
        "direction": SignalDirection.BUY,
        "confidence": Confidence(value=0.85),
        "source": SignalSource.NEWS,
    }
    return TradingSignal(**{**base, **kw})


def test_signal_without_expiry_never_expires() -> None:
    signal = _signal()
    assert signal.expires_at is None
    assert not signal.is_expired


def test_signal_expiry_must_be_after_creation() -> None:
    with pytest.raises(ValidationError):
        _signal(created_at=T0, expires_at=T0)
    with pytest.raises(ValidationError):
        _signal(created_at=T0, expires_at=T0 - timedelta(seconds=1))


def test_signal_rejects_positive_drawdown_and_non_positive_risk_reward() -> None:
    with pytest.raises(ValidationError):
        _signal(predicted_drawdown=Decimal("0.1"))
    with pytest.raises(ValidationError):
        _signal(risk_reward_ratio=Decimal("0"))


def test_signal_direction_and_confidence_helpers() -> None:
    buy = _signal()
    assert buy.is_bullish
    assert not buy.is_bearish
    assert buy.is_high_confidence
    assert str(buy) == "Signal(BUY 005930 @ 85%)"
    sell = _signal(direction="SELL", confidence=Confidence(value=0.5))
    assert sell.is_bearish
    assert not sell.is_high_confidence
    assert _signal(confidence=Confidence(value=0.7)).is_high_confidence  # D-02: ">= 0.7"


def test_signal_has_risk_metrics_needs_all_three() -> None:
    partial = _signal(predicted_return=Decimal("5"), predicted_drawdown=Decimal("-2"))
    assert not partial.has_risk_metrics()
    full = _signal(
        predicted_return=Decimal("5"),
        predicted_drawdown=Decimal("-2"),
        risk_reward_ratio=Decimal("2.5"),
    )
    assert full.has_risk_metrics()


# --- NewsArticle ------------------------------------------------------------


def _article(**kw: object) -> NewsArticle:
    base: dict[str, object] = {
        "title": "삼성전자 수주",
        "content": "본문",
        "source": "toss",
        "url": "https://example.com/a",
        "published_at": T0,
    }
    return NewsArticle(**{**base, **kw})


@pytest.mark.parametrize(
    "kw",
    [
        {"title": ""},
        {"content": ""},
        {"source": ""},
        {"url": "not a url"},
        {"category": "x" * 51},
    ],
)
def test_news_article_rejects_invalid_fields(kw: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _article(**kw)


def test_news_article_ticker_helpers_deduplicate() -> None:
    article = _article()
    assert not article.has_tickers
    samsung = Ticker(value="005930")
    article.add_ticker(samsung)
    article.add_ticker(Ticker(value="005930"))
    assert article.ticker_count == 1
    assert article.mentions_ticker(samsung)
    assert not article.mentions_ticker(Ticker(value="000660"))


def test_news_article_sentiment_and_analysis() -> None:
    article = _article()
    assert not article.is_analyzed
    article.set_sentiment(Sentiment.bullish())
    article.set_analysis_result({"score": 0.8})
    assert article.is_analyzed
    assert article.analysis_result == {"score": 0.8}
