"""runtime_env: each reader parses exactly as the os.environ code it replaced (ADR-007)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from daytrade_it.application.news import mention_prefilter
from daytrade_it.shared.config.runtime_env import (
    AnthropicEnv,
    GptqDatabaseEnv,
    KiwoomEnv,
    MigrationDatabaseEnv,
    NewsPrefilterEnv,
    NewsShadowEnv,
    OpenAIKeyEnv,
    secret_value,
)

_ALL_VARS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GPTQ_OPENAI_API_KEY",
    "DAYTRADE_NEWS_PREFILTER",
    "DAYTRADE_NEWS_PREFILTER_MAX_CODES",
    "DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES",
    "DAYTRADE_NEWS_V4_SHADOW",
    "GPTQ_DATABASE_URL",
    "KIWOOM_APP_KEY",
    "KIWOOM_APP_SECRET",
    "GPTQ_KIWOOM_IS_MOCK",
)

#: Raw values that exercise every parsing edge (case, whitespace, junk, empty).
_RAW = [
    "1",
    "0",
    "true",
    "TRUE",
    " On ",
    "yes",
    "no",
    "off",
    "false",
    "FALSE",
    " false",
    "",
    "  ",
    "junk",
    "7",
    " 12 ",
    "-3",
    "1_000",
    "1.5",
    "0x10",
]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ALL_VARS:
        monkeypatch.delenv(name, raising=False)


# --- old expressions, verbatim, as the reference -----------------------------------


def _old_switch(raw: str | None, default: bool) -> bool:
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return default


def _old_threshold(raw: str | None, default: int) -> int:
    if raw is not None:
        try:
            return int(raw.strip())
        except ValueError:
            return default
    return default


def _old_v4(raw: str | None) -> bool:
    value = "" if raw is None else raw
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _old_is_mock(raw: str | None) -> bool:
    value = "true" if raw is None else raw
    return value.lower() != "false"


# --- prefilter -------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, *_RAW])
def test_prefilter_switch_matches_the_old_parser(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    if raw is not None:
        monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER", raw)
    assert mention_prefilter.prefilter_enabled() is _old_switch(
        raw, mention_prefilter.PREFILTER_ENABLED
    )


@pytest.mark.parametrize("raw", [None, *_RAW])
def test_prefilter_thresholds_match_the_old_parser(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    if raw is not None:
        monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_MAX_CODES", raw)
        monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES", raw)
    assert mention_prefilter.fanout_max() == _old_threshold(raw, mention_prefilter.FANOUT_MAX)
    assert mention_prefilter.index_fanout_min() == _old_threshold(
        raw, mention_prefilter.INDEX_FANOUT_MIN
    )


def test_prefilter_unset_reads_as_none_and_junk_never_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = NewsPrefilterEnv()
    assert (env.enabled, env.max_codes, env.index_min_codes) == (None, None, None)
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER", "maybe")
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_MAX_CODES", "eleven")
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES", "")
    env = NewsPrefilterEnv()
    assert (env.enabled, env.max_codes, env.index_min_codes) == (False, None, None)


def test_prefilter_fallback_reads_the_module_default_at_call_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(mention_prefilter, "FANOUT_MAX", 99)
    monkeypatch.setattr(mention_prefilter, "INDEX_FANOUT_MIN", 42)
    monkeypatch.setattr(mention_prefilter, "PREFILTER_ENABLED", True)
    assert mention_prefilter.fanout_max() == 99
    assert mention_prefilter.index_fanout_min() == 42
    assert mention_prefilter.prefilter_enabled() is True
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_MAX_CODES", "junk")
    assert mention_prefilter.fanout_max() == 99
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER", "")
    assert mention_prefilter.prefilter_enabled() is False  # set-but-empty is "off"


def test_prefilter_override_skips_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER_MAX_CODES", "3")
    assert mention_prefilter.fanout_max(8) == 8
    assert mention_prefilter.index_fanout_min(0) == 0


# --- v4 shadow, Kiwoom ---------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, *_RAW])
def test_v4_shadow_matches_the_old_parser(monkeypatch: pytest.MonkeyPatch, raw: str | None) -> None:
    if raw is not None:
        monkeypatch.setenv("DAYTRADE_NEWS_V4_SHADOW", raw)
    assert NewsShadowEnv().v4_shadow is _old_v4(raw)


@pytest.mark.parametrize("raw", [None, *_RAW])
def test_kiwoom_is_mock_matches_the_old_parser(
    monkeypatch: pytest.MonkeyPatch, raw: str | None
) -> None:
    monkeypatch.setenv("KIWOOM_APP_KEY", "k")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
    if raw is not None:
        monkeypatch.setenv("GPTQ_KIWOOM_IS_MOCK", raw)
    assert KiwoomEnv().is_mock is _old_is_mock(raw)


def test_kiwoom_is_mock_does_not_strip_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KIWOOM_APP_KEY", "k")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
    monkeypatch.setenv("GPTQ_KIWOOM_IS_MOCK", " false")
    assert KiwoomEnv().is_mock is True
    monkeypatch.setenv("GPTQ_KIWOOM_IS_MOCK", "False")
    assert KiwoomEnv().is_mock is False


def test_kiwoom_credentials_are_required_and_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KIWOOM_APP_SECRET", "very-secret-value")
    with pytest.raises(ValidationError) as excinfo:
        KiwoomEnv()
    message = str(excinfo.value)
    assert "KIWOOM_APP_KEY" in message
    assert "very-secret-value" not in message  # hide_input_in_errors

    monkeypatch.setenv("KIWOOM_APP_KEY", "the-key")
    env = KiwoomEnv()
    assert env.app_key.get_secret_value() == "the-key"  # pragma: allowlist secret
    assert env.app_secret.get_secret_value() == "very-secret-value"  # pragma: allowlist secret
    assert "the-key" not in repr(env)


def test_names_are_case_sensitive_like_os_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("kiwoom_app_key", "lower")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
    with pytest.raises(ValidationError):
        KiwoomEnv()
    monkeypatch.setenv("anthropic_api_key", "lower")
    assert AnthropicEnv().api_key is None


# --- database URLs -------------------------------------------------------------------


def test_gptq_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match="GPTQ_DATABASE_URL"):
        GptqDatabaseEnv()
    monkeypatch.setenv("GPTQ_DATABASE_URL", "postgresql://x/y")  # pragma: allowlist secret
    url = GptqDatabaseEnv().database_url.get_secret_value()
    assert url == "postgresql://x/y"  # pragma: allowlist secret


def test_migration_database_url_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    assert secret_value(MigrationDatabaseEnv().database_url) is None
    monkeypatch.setenv("GPTQ_DATABASE_URL", "")
    assert secret_value(MigrationDatabaseEnv().database_url) == ""  # falsy: alembic.ini wins


# --- API keys --------------------------------------------------------------------------


def test_anthropic_key_unset_empty_and_set(monkeypatch: pytest.MonkeyPatch) -> None:
    assert secret_value(AnthropicEnv().api_key) is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert secret_value(AnthropicEnv().api_key) == ""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert secret_value(AnthropicEnv().api_key) == "sk-test"  # pragma: allowlist secret


@pytest.mark.parametrize(
    "first, second",
    [(None, None), ("", None), (None, ""), ("", ""), ("a", "b"), ("", "b"), (None, "b")],
)
def test_openai_key_matches_the_old_or_chain(
    monkeypatch: pytest.MonkeyPatch, first: str | None, second: str | None
) -> None:
    if first is not None:
        monkeypatch.setenv("OPENAI_API_KEY", first)
    if second is not None:
        monkeypatch.setenv("GPTQ_OPENAI_API_KEY", second)
    assert OpenAIKeyEnv().resolved_api_key() == (first or second)


def test_dotenv_files_are_never_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = ["ANTHROPIC_API_KEY=dotenv", "DAYTRADE_NEWS_V4_SHADOW=1"]  # pragma: allowlist secret
    (tmp_path / ".env").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert AnthropicEnv().api_key is None
    assert NewsShadowEnv().v4_shadow is False
