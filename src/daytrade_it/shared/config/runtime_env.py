"""Typed readers for the environment variables the live path reads directly.

Each class reads a few variables from ``os.environ`` under their existing names
(field aliases) and parses them exactly as the call sites did before (ADR-007).
They never read a ``.env`` file -- the daemon exports its environment from the
shell -- and they never cache: build one where the old code read ``os.environ``
so the read happens at the same moment (import time or call time).

The root ``Settings`` in ``settings.py`` (``GPTQ_*`` prefix, ``.env`` file) is
separate and unchanged.
"""

from __future__ import annotations

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: Values that turn a ``DAYTRADE_NEWS_*`` switch on, after ``strip().lower()``.
TRUTHY_VALUES: frozenset[str] = frozenset({"1", "true", "yes", "on"})


def secret_value(secret: SecretStr | None) -> str | None:
    """The plain value of an optional secret.

    Args:
        secret: The secret, or None when the variable is not set.

    Returns:
        The secret's string (possibly empty), or None.
    """
    return None if secret is None else secret.get_secret_value()


def parse_switch(value: object) -> object:
    """``raw.strip().lower() in TRUTHY_VALUES`` for a string; anything else unchanged.

    An empty or unknown string is False (off), not an error.

    Args:
        value: Raw environment value, or a default.

    Returns:
        The parsed bool for a string, else ``value`` itself.
    """
    if isinstance(value, str):
        return value.strip().lower() in TRUTHY_VALUES
    return value


def parse_int_or_none(value: object) -> object:
    """``int(raw.strip())`` for a string, None when that raises; anything else unchanged.

    A malformed value must not take the daemon down, so it reads as "not set" and the
    caller falls back to its module default.

    Args:
        value: Raw environment value, or a default.

    Returns:
        The parsed int (or None) for a string, else ``value`` itself.
    """
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return None
    return value


class RuntimeEnv(BaseSettings):
    """Base of the runtime env readers: ``os.environ`` only, exact names, no secrets in errors.

    ``case_sensitive=True`` matches ``os.environ[...]`` (pydantic-settings would otherwise
    also accept a lower-case variable). ``hide_input_in_errors=True`` keeps a missing
    required variable's error from printing the other variables' values (API keys).
    """

    model_config = SettingsConfigDict(
        env_file=None,
        extra="ignore",
        case_sensitive=True,
        hide_input_in_errors=True,
    )


class AnthropicEnv(RuntimeEnv):
    """``ANTHROPIC_API_KEY`` for the news judge (``AnthropicClient``).

    Attributes:
        api_key: The API key; None when unset. An empty value stays empty (the client
            treats it as missing).
    """

    api_key: SecretStr | None = Field(default=None, alias="ANTHROPIC_API_KEY")


class OpenAIKeyEnv(RuntimeEnv):
    """The legacy MCP server's OpenAI key: ``OPENAI_API_KEY``, else ``GPTQ_OPENAI_API_KEY``.

    Attributes:
        openai_api_key: ``OPENAI_API_KEY``, or None.
        gptq_openai_api_key: ``GPTQ_OPENAI_API_KEY``, or None.
    """

    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    gptq_openai_api_key: SecretStr | None = Field(default=None, alias="GPTQ_OPENAI_API_KEY")

    def resolved_api_key(self) -> str | None:
        """``OPENAI_API_KEY or GPTQ_OPENAI_API_KEY``: an empty first value falls through.

        Returns:
            The key to use, "" if only empty values are set, or None.
        """
        return secret_value(self.openai_api_key) or secret_value(self.gptq_openai_api_key)


class NewsPrefilterEnv(RuntimeEnv):
    """The mention prefilter's switch and thresholds (``application.news.mention_prefilter``).

    None means "not set (or a malformed number)": the caller then uses its module default
    (``PREFILTER_ENABLED``, ``FANOUT_MAX``, ``INDEX_FANOUT_MIN``), read at call time.

    Attributes:
        enabled: ``DAYTRADE_NEWS_PREFILTER`` in ``TRUTHY_VALUES``; any other set value is
            False.
        max_codes: ``DAYTRADE_NEWS_PREFILTER_MAX_CODES`` as an int.
        index_min_codes: ``DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES`` as an int.
    """

    enabled: bool | None = Field(default=None, alias="DAYTRADE_NEWS_PREFILTER")
    max_codes: int | None = Field(default=None, alias="DAYTRADE_NEWS_PREFILTER_MAX_CODES")
    index_min_codes: int | None = Field(
        default=None, alias="DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES"
    )

    @field_validator("enabled", mode="before")
    @classmethod
    def parse_enabled(cls, value: object) -> object:
        """Parse the switch with ``parse_switch`` (pydantic's bool rules differ).

        Args:
            value: Raw environment value, or the default.

        Returns:
            The parsed value.
        """
        return parse_switch(value)

    @field_validator("max_codes", "index_min_codes", mode="before")
    @classmethod
    def parse_threshold(cls, value: object) -> object:
        """Parse a threshold with ``parse_int_or_none`` (junk reads as unset, never raises).

        Args:
            value: Raw environment value, or the default.

        Returns:
            The parsed value.
        """
        return parse_int_or_none(value)


class NewsShadowEnv(RuntimeEnv):
    """``DAYTRADE_NEWS_V4_SHADOW``: the poller's v4 full-body shadow judgment (default off).

    Attributes:
        v4_shadow: True when the value is in ``TRUTHY_VALUES``; unset or anything else is
            False.
    """

    v4_shadow: bool = Field(default=False, alias="DAYTRADE_NEWS_V4_SHADOW")

    @field_validator("v4_shadow", mode="before")
    @classmethod
    def parse_v4_shadow(cls, value: object) -> object:
        """Parse the switch with ``parse_switch``.

        Args:
            value: Raw environment value, or the default.

        Returns:
            The parsed value.
        """
        return parse_switch(value)


class GptqDatabaseEnv(RuntimeEnv):
    """``GPTQ_DATABASE_URL`` (required): the poller's gptquant signal database.

    Constructing it without the variable raises ``pydantic.ValidationError``.

    Attributes:
        database_url: The DSN.
    """

    database_url: SecretStr = Field(alias="GPTQ_DATABASE_URL")


class MigrationDatabaseEnv(RuntimeEnv):
    """``GPTQ_DATABASE_URL`` (optional): the database alembic migrates when it is set.

    Attributes:
        database_url: The DSN, or None.
    """

    database_url: SecretStr | None = Field(default=None, alias="GPTQ_DATABASE_URL")


class KiwoomEnv(RuntimeEnv):
    """Kiwoom REST credentials and server choice for the poller's ``KiwoomAPI``.

    ``KIWOOM_APP_KEY`` and ``KIWOOM_APP_SECRET`` are required (``pydantic.ValidationError``
    when missing). These are the un-prefixed names the daemon exports from
    ``../quant-airflow/.env``, not the root settings' ``GPTQ_KIWOOM_*``.

    Attributes:
        app_key: ``KIWOOM_APP_KEY``.
        app_secret: ``KIWOOM_APP_SECRET``.
        is_mock: ``GPTQ_KIWOOM_IS_MOCK``: the mock server unless the value is exactly
            "false" ignoring case (no whitespace stripping); default True.
    """

    app_key: SecretStr = Field(alias="KIWOOM_APP_KEY")
    app_secret: SecretStr = Field(alias="KIWOOM_APP_SECRET")
    is_mock: bool = Field(default=True, alias="GPTQ_KIWOOM_IS_MOCK")

    @field_validator("is_mock", mode="before")
    @classmethod
    def parse_is_mock(cls, value: object) -> object:
        """``raw.lower() != "false"`` for a string; anything else unchanged.

        Args:
            value: Raw environment value, or the default.

        Returns:
            The parsed value.
        """
        if isinstance(value, str):
            return value.lower() != "false"
        return value
