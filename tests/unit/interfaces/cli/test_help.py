"""``--help`` must show the command summary, not the Google-style docstring sections."""

import pytest
from typer.testing import CliRunner

from daytrade_it.interfaces.cli.main import app


@pytest.mark.parametrize("command", ["analyze", "signals", "backtest", "trade"])
def test_help_stops_before_docstring_sections(command: str) -> None:
    result = CliRunner().invoke(app, [command, "--help"])

    assert result.exit_code == 0, result.output
    assert "Args:" not in result.output
    assert "Raises:" not in result.output
