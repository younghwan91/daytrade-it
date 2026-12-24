# MCP server

An optional [Model Context Protocol](https://modelcontextprotocol.io/) server that exposes parts of daytrade-it to an MCP client over stdio.
The news daemon does not use the server; it calls the same `execute_trade` function in-process
([`ARCHITECTURE.md`](../../ARCHITECTURE.md)). Most of the tools are a skeleton inherited from an earlier US-stock system.

## Run it

```bash
uv sync --extra dev
uv run python -m daytrade_it.interfaces.mcp.mcp_server   # JSON-RPC on stdin/stdout, logs on stderr
```

Client configuration:

```json
{
  "mcpServers": {
    "daytrade-it": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/daytrade-it", "python", "-m", "daytrade_it.interfaces.mcp.mcp_server"]
    }
  }
}
```

## Tools

The server started this way has no broker and no repositories. "Needs wiring" means the tool works only when a program builds
an `MCPToolContext` with those objects, as `AutoTrader` does for `execute_trade`.

| Tool | Started as above |
|---|---|
| `backtest` | Works with a market database (`GPTQ_QUANT_AIRFLOW_DB_*`) on the host that `krx-quant-core` allows. Costs and data are real; the strategy is a demo volume-momentum rule, so the result carries `strategy_is_placeholder: true`. |
| `get_system_status` | Works. Reports which components are missing. |
| `list_models` | Works. Lists `models/*/metadata.joblib`; the ML stack was removed, so it is normally empty. |
| `analyze_ticker` | Answers with price 0 and empty news. Prices and signals need wiring (broker, signal repository). |
| `get_signals` | Needs wiring (signal repository); without it the list is empty. |
| `get_portfolio` | Needs wiring (broker). |
| `get_trade_history` | Needs wiring (trade repository); without it the list is empty. |
| `execute_trade` | Needs wiring (signal repository, broker). |
| `close_position` | Needs wiring (broker). |
| `get_news` | Not implemented; always returns an error. |
| `get_price_history` | Not implemented; always returns an error. |
| `train_model` | Placeholder: needs a trainer, and returns fixed numbers marked `is_placeholder: true`. |

`tools/list` returns the parameters of each tool. Tickers are six-digit KRX codes such as `005930`.

## Order limits

`execute_trade` refuses to order unless every check passes: kill switch off, `LIMIT` with a `limit_price` inside the price band
around the current quote, a stored signal that has not expired, no duplicate holding, no serious DART filing (missing or stale filing
data also refuses), and `RiskManager` approval. `quantity` is ignored; every order is for one share.

## Errors

Protocol errors use the JSON-RPC codes in `MCPErrorCode`
([`mcp_server.py`](../../src/daytrade_it/interfaces/mcp/mcp_server.py)).
