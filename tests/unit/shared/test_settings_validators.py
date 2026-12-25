"""Validators of the nested settings models (explicit kwargs; no .env, no network)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from daytrade_it.shared.config import (
    DatabaseSettings,
    KrxNewsSettings,
    LogFormat,
    LoggingSettings,
    OpenAISettings,
    QuantAirflowDBSettings,
    SecuritySettings,
)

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
