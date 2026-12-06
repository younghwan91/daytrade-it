"""Edge cases for the domain value objects: boundaries, wrong types, arithmetic guards."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from daytrade_it.domain.value_objects import (
    Confidence,
    Percentage,
    Price,
    Sentiment,
    SentimentLabel,
    Ticker,
    Volume,
)


# --- Ticker -----------------------------------------------------------------


@pytest.mark.parametrize("value", ["00593A", "005 30", " 005930", "A05930"])
def test_ticker_rejects_non_digit_codes(value: str) -> None:
    with pytest.raises(ValidationError):
        Ticker(value=value)


def test_ticker_rejects_int_input() -> None:
    """A code read as an int loses its leading zeros; pydantic must not coerce it to str."""
    with pytest.raises(ValidationError):
        Ticker(value=5930)


def test_ticker_compares_equal_to_its_string_code() -> None:
    assert Ticker(value="005930") == "005930"
    assert Ticker(value="005930") != "000660"
    assert Ticker(value="005930") != Ticker(value="000660")


def test_ticker_is_frozen() -> None:
    ticker = Ticker(value="005930")
    with pytest.raises(ValidationError):
        ticker.value = "000660"


def test_ticker_repr() -> None:
    assert repr(Ticker(value="005930")) == "Ticker('005930')"


# --- Price ------------------------------------------------------------------


@pytest.mark.parametrize("value", [0, "0", Decimal("0.00"), -1])
def test_price_must_be_positive(value: object) -> None:
    with pytest.raises(ValidationError):
        Price(value=value)


def test_price_rejects_more_than_two_decimal_places() -> None:
    with pytest.raises(ValidationError):
        Price(value=Decimal("10.005"))


def test_price_accepts_two_decimal_places_and_coerces_inputs() -> None:
    assert Price(value="100.10").value == Decimal("100.10")
    assert Price(value=7).value == Decimal("7")
    assert Price(value=0.1).value == Decimal("0.1")


@pytest.mark.parametrize("value", [None, [1], {"v": 1}])
def test_price_rejects_unconvertible_types(value: object) -> None:
    with pytest.raises(ValidationError):
        Price(value=value)


def test_price_currency_is_upper_cased() -> None:
    assert Price(value=1, currency="krw").currency == "KRW"


@pytest.mark.parametrize("currency", ["KR", "KRWW", "K1W", ""])
def test_price_rejects_malformed_currency(currency: str) -> None:
    with pytest.raises(ValidationError):
        Price(value=1, currency=currency)


def test_price_add_and_subtract_same_currency() -> None:
    a = Price(value="1.50")
    b = Price(value="2.25")
    assert a.add(b).value == Decimal("3.75")
    assert b.subtract(a).value == Decimal("0.75")


def test_price_subtract_to_zero_or_below_raises() -> None:
    with pytest.raises(ValueError, match="positive"):
        Price(value=5).subtract(Price(value=5))
    with pytest.raises(ValueError, match="positive"):
        Price(value=5).subtract(Price(value=6))


def test_price_arithmetic_across_currencies_raises() -> None:
    usd = Price(value=1)
    krw = Price(value=1, currency="KRW")
    with pytest.raises(ValueError, match="different currencies"):
        usd.add(krw)
    with pytest.raises(ValueError, match="different currencies"):
        usd.subtract(krw)
    with pytest.raises(ValueError, match="different currencies"):
        _ = usd < krw


def test_price_multiply_rounds_half_up_to_cents() -> None:
    assert Price(value="10.01").multiply(Decimal("0.5")).value == Decimal("5.01")
    assert Price(value="10.00").multiply(2).value == Decimal("20.00")


@pytest.mark.parametrize("factor", [0, -1, Decimal("0.001")])
def test_price_multiply_to_non_positive_raises(factor: object) -> None:
    with pytest.raises(ValueError, match="positive"):
        Price(value="1.00").multiply(factor)


def test_price_ordering_and_type_mismatch() -> None:
    low, high = Price(value=1), Price(value=2)
    assert low < high
    assert low <= Price(value="1.00")
    assert high > low
    assert high >= low
    with pytest.raises(TypeError):
        _ = low < 5


def test_numerically_equal_prices_share_hash() -> None:
    assert Price(value=1.0) == Price(value="1.00")
    assert len({Price(value=1.0), Price(value="1.00")}) == 1


def test_price_str_formats_two_decimals() -> None:
    assert str(Price(value=1)) == "USD 1.00"
    assert str(Price(value="185.5", currency="KRW")) == "KRW 185.50"


# --- Volume -----------------------------------------------------------------


def test_volume_zero_is_allowed() -> None:
    assert Volume(value=0).value == 0


def test_volume_subtract_to_zero_and_below() -> None:
    assert (Volume(value=5) - Volume(value=5)).value == 0
    with pytest.raises(ValueError, match="negative"):
        _ = Volume(value=5) - Volume(value=10)


def test_volume_rejects_fractional_float() -> None:
    with pytest.raises(ValidationError):
        Volume(value=1.5)


def test_volume_coerces_numeric_string() -> None:
    assert Volume(value="1000").value == 1000


def test_volume_add_non_volume_raises_type_error() -> None:
    with pytest.raises(TypeError):
        _ = Volume(value=1) + 1


def test_volume_ordering_and_int_equality() -> None:
    ordered = sorted([Volume(value=3), Volume(value=1), Volume(value=2)])
    assert [v.value for v in ordered] == [1, 2, 3]
    assert Volume(value=100) == 100
    assert str(Volume(value=1234567)) == "1,234,567"


# --- Confidence -------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "low", "medium", "high"),
    [
        (0.0, True, False, False),
        (0.3, False, True, False),
        (0.7, False, True, False),
        (0.71, False, False, True),
        (1.0, False, False, True),
    ],
)
def test_confidence_bucket_boundaries(value: float, low: bool, medium: bool, high: bool) -> None:
    conf = Confidence(value=value)
    assert (conf.is_low, conf.is_medium, conf.is_high) == (low, medium, high)


@pytest.mark.parametrize("value", [-0.01, 1.01, float("nan"), float("inf")])
def test_confidence_out_of_range_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        Confidence(value=value)


def test_confidence_rejects_none() -> None:
    with pytest.raises(ValidationError):
        Confidence(value=None)


def test_confidence_formatting_and_float_equality() -> None:
    conf = Confidence(value=0.25)
    assert conf.as_percentage == 25.0
    assert str(Confidence(value=0.5)) == "50%"
    assert Confidence(value=0.5) == 0.5
    assert Confidence(value=0.2) < Confidence(value=0.4)
    assert max(Confidence(value=0.2), Confidence(value=0.9)).value == 0.9


# --- Percentage -------------------------------------------------------------


def test_percentage_arithmetic() -> None:
    assert Percentage(value=10.0) + Percentage(value=5.0) == Percentage(value=15.0)
    assert Percentage(value=10.0) - Percentage(value=2.5) == Percentage(value=7.5)
    assert Percentage(value=10.0) * 2 == Percentage(value=20.0)
    assert Percentage(value=15.0) == 15


def test_percentage_negative_values_are_allowed() -> None:
    pct = Percentage(value=-2.5)
    assert pct.as_basis_points == -250.0
    assert pct.as_decimal == pytest.approx(-0.025)


def test_percentage_of_int_and_zero() -> None:
    assert Percentage(value=10.0).of(200) == pytest.approx(20.0)
    assert Percentage(value=0.0).of(12345) == 0.0


def test_percentage_type_mismatch() -> None:
    with pytest.raises(TypeError):
        _ = Percentage(value=1.0) < 2
    with pytest.raises(TypeError):
        _ = Percentage(value=1.0) + 1.0
    with pytest.raises(ValidationError):
        Percentage(value="abc")


def test_percentage_str() -> None:
    assert str(Percentage(value=12.5)) == "12.50%"


# --- Sentiment --------------------------------------------------------------


def test_sentiment_label_is_case_insensitive() -> None:
    sentiment = Sentiment(score=-1.0, label="bearish", confidence=0.0)
    assert sentiment.label == SentimentLabel.BEARISH
    assert sentiment.is_bearish


@pytest.mark.parametrize("label", ["POSITIVE", 5, None])
def test_sentiment_rejects_unknown_label(label: object) -> None:
    with pytest.raises(ValidationError):
        Sentiment(score=0.0, label=label, confidence=0.5)


def test_sentiment_score_label_consistency() -> None:
    with pytest.raises(ValidationError):
        Sentiment(score=-0.1, label="BULLISH", confidence=0.5)
    with pytest.raises(ValidationError):
        Sentiment(score=0.1, label="BEARISH", confidence=0.5)
    # zero is allowed on either side, and NEUTRAL has no sign constraint
    assert Sentiment(score=0.0, label="BULLISH", confidence=0.5).is_bullish
    assert Sentiment(score=0.5, label="NEUTRAL", confidence=0.5).is_neutral


@pytest.mark.parametrize("score", [-1.0001, 1.0001])
def test_sentiment_score_bounds_are_inclusive_of_one(score: float) -> None:
    with pytest.raises(ValidationError):
        Sentiment(score=score, label="NEUTRAL", confidence=0.5)
    assert Sentiment(score=1.0, label="BULLISH", confidence=1.0).score == 1.0


def test_sentiment_confidence_bounds() -> None:
    with pytest.raises(ValidationError):
        Sentiment(score=0.0, label="NEUTRAL", confidence=1.1)


def test_sentiment_factories_reject_wrong_sign() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        Sentiment.bullish(score=-0.1)
    with pytest.raises(ValueError, match="non-positive"):
        Sentiment.bearish(score=0.1)


def test_sentiment_str_and_equality() -> None:
    sentiment = Sentiment.bullish(score=0.8, confidence=0.9)
    assert str(sentiment) == "BULLISH (score=0.80, confidence=90%)"
    assert sentiment == Sentiment(score=0.8, label="BULLISH", confidence=0.9)
    assert sentiment != Sentiment.bullish(score=0.8, confidence=0.5)
