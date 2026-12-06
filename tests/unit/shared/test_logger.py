"""configure_logging: console stream (audit A-17) and JSON tracebacks (A-18).

The stdio MCP server reserves stdout for JSON-RPC frames, so it must be able to
point the console handler elsewhere. Everyone else (cron poller/daemon redirect
stdout into data/*.log) keeps the stdout default, looked up at call time.
"""

from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator

import pytest
import structlog

from daytrade_it.shared.logging import configure_logging, get_logger
from daytrade_it.shared.logging import logger as logger_module


@pytest.fixture(autouse=True)
def _restore_logging() -> Iterator[None]:
    """configure_logging rewires the process-wide root logger; put it back."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    structlog_config = structlog.get_config()
    configured = logger_module._configured
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    structlog.configure(**structlog_config)
    logger_module._configured = configured


def test_stream_receives_logs_and_stdout_stays_clean(
    capsys: pytest.CaptureFixture[str],
) -> None:
    buf = io.StringIO()
    configure_logging(stream=buf)

    get_logger("daytrade_it.tests.logger_stream").info("stream-marker")

    assert "stream-marker" in buf.getvalue()
    assert capsys.readouterr().out == ""


def test_default_stream_is_stdout_resolved_at_call_time(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()

    get_logger("daytrade_it.tests.logger_default").info("default-marker")

    assert "default-marker" in capsys.readouterr().out


def test_reconfigure_redirects_already_cached_logger(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Module-level loggers are cached on first use; a later reconfigure must still move them."""
    configure_logging()
    log = get_logger("daytrade_it.tests.logger_cached")
    log.info("before-marker")
    assert "before-marker" in capsys.readouterr().out

    buf = io.StringIO()
    configure_logging(stream=buf)
    log.info("after-marker")

    assert "after-marker" in buf.getvalue()
    assert capsys.readouterr().out == ""


def test_json_structlog_exception_renders_traceback() -> None:
    """Audit A-18: logger.exception rendered `"exc_info": true` with no traceback."""
    buf = io.StringIO()
    configure_logging(format="json", stream=buf)

    try:
        raise ValueError("bad input")
    except ValueError:
        get_logger("daytrade_it.tests.logger_exc").exception("boom")

    record = json.loads(buf.getvalue())
    assert record["event"] == "boom"
    assert "Traceback" in record["exception"]
    assert "ValueError: bad input" in record["exception"]
    assert "exc_info" not in record


def test_json_stdlib_exception_renders_traceback() -> None:
    """Plain stdlib loggers (third-party code) go through foreign_pre_chain; same result."""
    buf = io.StringIO()
    configure_logging(format="json", stream=buf)

    try:
        raise ValueError("bad input")
    except ValueError:
        logging.getLogger("daytrade_it.tests.logger_exc_stdlib").exception("boom")

    record = json.loads(buf.getvalue())
    assert record["event"] == "boom"
    assert "Traceback" in record["exception"]
    assert "ValueError: bad input" in record["exception"]
    assert "exc_info" not in record
