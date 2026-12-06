"""Regression tests for MCP tool discovery metadata.

``tools.py`` uses ``from __future__ import annotations``, so a plain
``inspect.signature`` sees every annotation as a string: the ``Annotated``
descriptions vanished and each type became the whole annotation text.
"""

from __future__ import annotations

from daytrade_it.interfaces.mcp.tools import get_mcp_tools, get_tool_schema


def _tool(name: str) -> dict:
    by_name = {t["name"]: t for t in get_mcp_tools()}
    assert name in by_name, sorted(by_name)
    return by_name[name]


def test_get_news_parameters_carry_annotated_descriptions() -> None:
    params = {p["name"]: p for p in _tool("get_news")["parameters"]}

    assert params["ticker"]["description"] == "KRX 6-digit stock code (e.g., '005930')"
    assert params["ticker"]["type"] == "str"
    assert params["ticker"]["required"] is True
    assert params["hours"]["type"] == "int"
    assert params["hours"]["default"] == 24
    assert params["hours"]["required"] is False
    assert params["analyze_sentiment"]["type"] == "bool"


def test_every_tool_parameter_has_a_description_and_plain_type() -> None:
    tools = get_mcp_tools()
    assert tools

    for tool in tools:
        for param in tool["parameters"]:
            where = f"{tool['name']}.{param['name']}"
            assert param["description"], where
            assert "Annotated" not in param["type"], where


def test_tool_schema_lists_the_same_tools() -> None:
    schema = get_tool_schema()

    assert [t["name"] for t in schema["tools"]] == [t["name"] for t in get_mcp_tools()]
