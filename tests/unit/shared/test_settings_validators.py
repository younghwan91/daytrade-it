"""Validators of the nested settings models (explicit kwargs; no .env, no network)."""

from datetime import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from daytrade_it.shared.config import (
    BrokerSettings,
    DatabaseSettings,
    KrxNewsSettings,
    LogFormat,
    LoggingSettings,
    OpenAISettings,
    QuantAirflowDBSettings,
    SecuritySettings,
    TradingSettings,
)

_BROKER_ENV = (
    "GPTQ_BROKER_TYPE",
    "BROKER_TYPE",
    "GPTQ_KIWOOM_APP_KEY",
    "GPTQ_KIWOOM_APP_SECRET",
    "GPTQ_KIWOOM_IS_MOCK",
    "GPTQ_ALPACA_API_KEY",
    "GPTQ_ALPACA_SECRET_KEY",
    "GPTQ_ALPACA_BASE_URL",
)


@pytest.fixture
def clean_broker_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in _BROKER_ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


# --- TradingSettings --------------------------------------------------------


def test_trading_window_strips_whitespace_and_accepts_single_digit_hour() -> None:
    settings = TradingSettings(window_start=" 9:15 ", window_end="15:30")
    assert settings.window_start == time(9, 15)
    assert settings.window_end == time(15, 30)


def test_trading_window_accepts_time_objects() -> None:
    settings = TradingSettings(window_start=time(0, 0), window_end=time(23, 59))
    assert (settings.window_start, settings.window_end) == (time(0, 0), time(23, 59))


@pytest.mark.parametrize("value", ["24:00", "09:60", "9:5", "0930", "ab:cd", "", 930, None])
def test_trading_window_rejects_malformed_values(value: object) -> None:
    with pytest.raises(ValidationError):
        TradingSettings(window_start=value, window_end="15:30")


@pytest.mark.parametrize(("start", "end"), [("10:00", "10:00"), ("15:30", "09:00")])
def test_trading_window_end_must_be_after_start(start: str, end: str) -> None:
    with pytest.raises(ValidationError, match="end must be after"):
        TradingSettings(window_start=start, window_end=end)


@pytest.mark.parametrize(
    "kw",
    [
        {"min_signal_confidence": 1.5},
        {"min_signal_confidence": -0.1},
        {"position_risk_percent": 100.1},
        {"max_daily_loss": -1.0},
    ],
)
def test_trading_numeric_bounds(kw: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        TradingSettings(window_start="09:00", window_end="15:30", **kw)


# --- LoggingSettings --------------------------------------------------------


@pytest.mark.parametrize("value", ["", None])
def test_logging_file_empty_means_no_file(value: object) -> None:
    assert LoggingSettings(file=value).file is None


def test_logging_file_string_becomes_path() -> None:
    assert LoggingSettings(file="logs/x.log").file == Path("logs/x.log")


def test_logging_level_and_format_validation() -> None:
    assert LoggingSettings(format="console").format == LogFormat.CONSOLE
    with pytest.raises(ValidationError):
        LoggingSettings(level="TRACE")
    with pytest.raises(ValidationError):
        LoggingSettings(format="xml")


# --- SecuritySettings -------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://a, http://b", ["http://a", "http://b"]),
        ('["http://x", "http://y"]', ["http://x", "http://y"]),
        (["http://z"], ["http://z"]),
        (("http://t",), ["http://t"]),
    ],
)
def test_cors_origins_parsing(value: object, expected: list[str]) -> None:
    assert SecuritySettings(cors_origins=value).cors_origins == expected


def test_cors_origins_malformed_json_array_is_rejected() -> None:
    with pytest.raises(ValidationError):
        SecuritySettings(cors_origins="[not json")


# --- DatabaseSettings / QuantAirflowDBSettings ------------------------------


def test_database_url_is_upgraded_to_asyncpg_driver() -> None:
    settings = DatabaseSettings(url="postgresql://localhost:5432/gptquant")
    assert settings.url.scheme == "postgresql+asyncpg"


def test_database_rejects_non_postgres_url_and_bad_pool_size() -> None:
    with pytest.raises(ValidationError):
        DatabaseSettings(url="mysql://localhost:3306/db")
    with pytest.raises(ValidationError):
        DatabaseSettings(pool_size=0)


def test_quant_airflow_db_configuration_and_port_bounds() -> None:
    assert not QuantAirflowDBSettings(password="").is_configured
    assert QuantAirflowDBSettings(password="dummy").is_configured  # pragma: allowlist secret
    with pytest.raises(ValidationError):
        QuantAirflowDBSettings(port=0)
    with pytest.raises(ValidationError):
        QuantAirflowDBSettings(port=65536)


# --- API-key flags ----------------------------------------------------------


def test_openai_and_dart_key_flags() -> None:
    assert not OpenAISettings(api_key="").is_configured
    assert OpenAISettings(api_key="dummy").is_configured  # pragma: allowlist secret
    assert not KrxNewsSettings(dart_api_key="").is_dart_configured
    assert KrxNewsSettings(dart_api_key="dummy").is_dart_configured  # pragma: allowlist secret


def test_krx_news_poll_interval_bounds() -> None:
    with pytest.raises(ValidationError):
        KrxNewsSettings(toss_poll_interval_seconds=5.0)
    with pytest.raises(ValidationError):
        KrxNewsSettings(toss_failure_threshold=0)


# --- BrokerSettings ---------------------------------------------------------


def test_alpaca_base_url_trailing_slash_is_stripped(clean_broker_env: pytest.MonkeyPatch) -> None:
    settings = BrokerSettings(alpaca_base_url="https://paper-api.alpaca.markets/")
    assert settings.alpaca_base_url == "https://paper-api.alpaca.markets"
    assert settings.is_paper_trading


def test_alpaca_base_url_requires_http_scheme(clean_broker_env: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError):
        BrokerSettings(alpaca_base_url="ftp://paper-api.alpaca.markets")


def test_kiwoom_requires_app_secret(clean_broker_env: pytest.MonkeyPatch) -> None:
    clean_broker_env.setenv("GPTQ_BROKER_TYPE", "kiwoom")
    clean_broker_env.setenv("GPTQ_KIWOOM_APP_KEY", "test-app-key")
    with pytest.raises(ValidationError, match="app secret"):
        BrokerSettings()


def test_alpaca_requires_api_key(clean_broker_env: pytest.MonkeyPatch) -> None:
    clean_broker_env.setenv("GPTQ_BROKER_TYPE", "alpaca")
    with pytest.raises(ValidationError, match="Alpaca API key"):
        BrokerSettings()


@pytest.mark.parametrize(("is_mock", "paper"), [("true", True), ("false", False)])
def test_kiwoom_paper_flag_follows_mock_server(
    clean_broker_env: pytest.MonkeyPatch, is_mock: str, paper: bool
) -> None:
    clean_broker_env.setenv("GPTQ_BROKER_TYPE", "kiwoom")
    clean_broker_env.setenv("GPTQ_KIWOOM_APP_KEY", "test-app-key")
    clean_broker_env.setenv("GPTQ_KIWOOM_APP_SECRET", "test-app-secret")
    clean_broker_env.setenv("GPTQ_KIWOOM_IS_MOCK", is_mock)
    assert BrokerSettings().is_paper_trading is paper
