"""The stdio MCP server keeps stdout for JSON-RPC only (audit A-17).

Log lines on stdout interleave with protocol responses and corrupt the
client's stream, so the entry point routes logging to stderr before the
server is created.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest
import structlog

from daytrade_it.interfaces.mcp import mcp_server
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


def test_configure_stdio_logging_routes_logs_to_stderr(
    capsys: pytest.CaptureFixture[str],
) -> None:
    mcp_server.configure_stdio_logging()

    mcp_server.logger.info("mcp-stdio-marker")

    out, err = capsys.readouterr()
    assert out == ""
    assert "mcp-stdio-marker" in err


async def test_main_configures_logging_before_creating_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class _FakeServer:
        async def run(self) -> None:
            calls.append("run")

    def fake_create_server(**_kwargs: object) -> _FakeServer:
        calls.append("create_server")
        return _FakeServer()

    monkeypatch.setattr(mcp_server, "configure_stdio_logging", lambda: calls.append("logging"))
    monkeypatch.setattr(mcp_server, "create_server", fake_create_server)

    await mcp_server.main()

    assert calls == ["logging", "create_server", "run"]
