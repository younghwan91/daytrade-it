"""Documented names must exist in the code: env variables, MCP tools, the agent rules link."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError
from pydantic_settings import BaseSettings

from daytrade_it.interfaces.mcp.tools import get_mcp_tools
from daytrade_it.shared.config import runtime_env, settings

ROOT = Path(__file__).resolve().parents[2]
#: Read by scripts through ``os.environ``, not through a settings class.
SCRIPT_VARIABLES = {"KR_QUANT_DB"}


def _settings_variables() -> set[str]:
    names: set[str] = set()
    for cls in vars(settings).values():
        if not (isinstance(cls, type) and issubclass(cls, BaseSettings)) or cls is BaseSettings:
            continue
        prefix = str(cls.model_config.get("env_prefix", ""))
        for name, field in cls.model_fields.items():
            nested = isinstance(field.annotation, type) and issubclass(field.annotation, BaseModel)
            if not nested:
                names.add(str(field.validation_alias or f"{prefix}{name}").upper())
    return names


def _runtime_variables() -> tuple[set[str], set[str]]:
    """(all, required) aliases of the classes the poller reads its environment through."""
    known: set[str] = set()
    required: set[str] = set()
    for cls in vars(runtime_env).values():
        if isinstance(cls, type) and issubclass(cls, runtime_env.RuntimeEnv):
            for field in cls.model_fields.values():
                known.add(str(field.alias))
                if field.is_required():
                    required.add(str(field.alias))
    return known, required


def test_env_example_lists_only_variables_the_code_reads() -> None:
    """Six names lacked `TRADING_`, so setting them did nothing (O-01)."""
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    listed = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", text, flags=re.MULTILINE))
    runtime, required = _runtime_variables()
    assert listed - _settings_variables() - runtime - SCRIPT_VARIABLES == set()
    assert required | {"ANTHROPIC_API_KEY"} <= listed


def test_mcp_readme_lists_exactly_the_registered_tools() -> None:
    text = (ROOT / "docs/mcp/README.md").read_text(encoding="utf-8")
    listed = re.findall(r"^\| `(\w+)` \|", text, flags=re.MULTILINE)
    assert sorted(listed) == sorted(t["name"] for t in get_mcp_tools())


def test_claude_md_gives_agents_the_rules_in_agents_md() -> None:
    """Appending to the symlink's text once left a file that only said "AGENTS.md"."""
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8") == (ROOT / "AGENTS.md").read_text(
        encoding="utf-8"
    )


def test_settings_errors_do_not_repeat_the_rejected_value(monkeypatch: pytest.MonkeyPatch) -> None:
    url = "mysql://user:hunter2@host/db"  # pragma: allowlist secret
    monkeypatch.setenv("GPTQ_DATABASE_URL", url)
    with pytest.raises(ValidationError) as caught:
        settings.DatabaseSettings()
    assert "hunter2" not in str(caught.value)
