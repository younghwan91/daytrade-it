<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/wordmark-dark.svg">
  <img alt="daytrade-it" src="docs/images/brand/wordmark-light.svg" width="216" height="52">
</picture>

# daytrade-it

**KOSPI/KOSDAQ news day-trading system, and the research that measures whether it has an edge.**

Judges Toss news and DART disclosures with Anthropic Claude Haiku, and validates orders through a disclosure risk gate and Kiwoom broker adapter.

[![CI](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml/badge.svg)](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[Guide](docs/guide.en.md) · [Research](docs/research/README.md) · [MCP tools](docs/mcp/README.md) · [한국어](README.md)

</div>

> **Status — real-money trading is stopped.** Live entries have been halted since 2026-09-17 (kill switch `data/live_STOP`);
> the news daemon, which then only kept judgments and a paper ledger, has been off since 2026-12-11 because Toss blocks its news API.
> Measurements indexed in [`docs/research/`](docs/research/README.md) show **no edge over round-trip costs (about 36.7 bp)** for this way of trading news.
> Closed hypotheses, pre-registrations, and the forward gate are documented there. Treat this repository as a research record and reference implementation, not a profitable strategy.

## Key results

All from [`docs/research/README.md`](docs/research/README.md), with negative results included as measured.

- **Verdict: no edge over the ~36.7 bp round-trip cost.** Selection, entry timing, exits, latency, ranking, and pyramiding were each closed at least once.
- **Forward gate: 3 of 7 conditions pass (`promote=false`).** The +38.8 bp/trade mean relies on one trade (+3,022 bp); excluding the top 1% leaves -16.4 bp, with a Deflated Sharpe of 0.005 (55 trades, 2026-10-05).
- **Ranking works, profit does not.** Stage-1 confirm IC reached 0.132 (t=8.3), yet the economic curve is negative everywhere; pre-registered Stage 2/3 entry and exit timing missed the baseline ([result](docs/research/2026-10-05-stage23-result.md)).
- **Agent-loop search over ~1,000 structures (autoresearch) rejected.** Net return is -2.4 bp, with alpha concentrated in 1.4% of trades and one ticker ([doc](docs/research/2026-10-24-autoresearch.md)).
- **One persistent non-news pattern:** over 11 years, overnight averages +25.7 bp/day while intraday averages -28.6 bp/day; a 15:00 exit starts into this headwind every day.

## Try it now (no keys, no DB)

```bash
git clone https://github.com/younghwan91/daytrade-it.git && cd daytrade-it && uv sync --extra dev
uv run python scripts/demo_cost_wall.py 10000   # round-trip cost in bp of a flat 1-share trade
uv run pytest tests/unit --no-cov -q            # unit tests without keys or a database
```

Model default round-trip costs at 10,000 KRW are 33.0 bp on KOSPI and 53.0 bp on KOSDAQ (the 36.7 bp above is the same model weighted by the measured pool's market mix, 81.7% KOSPI). See the [Project guide](docs/guide.en.md#full-setup) for full setup with Docker and database migrations.

## What is in here

| Area | What it does |
|---|---|
| **Risk gate** (`domain/services/risk_gate.py`) | Classifies DART disclosures (delisting, trading halt, audit-opinion refusal, embezzlement, ...) and blocks entries regardless of signal. It can also decide a forced exit, but the trading path does not use that yet. |
| **News judging** (`infrastructure/external/`) | Toss and DART pollers, plus an Anthropic client that judges news. |
| **Signals and trading** (`application/`, `scripts/news_signal_poller.py`) | Turns judgments into entries and exits (one-share limit orders, price band, per-day and per-stock caps, paper mode). |
| **Broker** (`infrastructure/brokers/`) | Kiwoom limit orders, plus paper and simulated brokers. Market orders are refused because the market-order code is unverified. |
| **Backtest / replay** | Replays the live trading code over historical bars with the Korean cost model; runs on a designated host only (enforced by a guard in `krx-quant-core`). |
| **Research** (`scripts/eval/`, `docs/research/`) | Measurement scripts, pre-registrations (`docs/research/frozen/`), and written verdicts. |
| **Interfaces** | `gptq` CLI, FastAPI app, and an MCP server for AI agents ([`docs/mcp/README.md`](docs/mcp/README.md)). |

The FastAPI app and `gptq` CLI are inherited from the earlier US-equities system and are not used in the live trading path. See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the actual runtime flow.

Market-generic logic (tick sizes, cost model, disclosure risk gate, Kiwoom constants) lives in [`krx-quant-core`](https://github.com/younghwan91/krx-quant-core); `risk_gate.py`, `cost_model.py`, and `tick_size.py` here are thin re-exports.

## Documentation

| Doc | What's inside |
|---|---|
| [Project guide](docs/guide.en.md) | Full setup, architecture, directory layout, configuration, testing |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | Runtime data flow, layer/call graphs, external API/DB/file/env specs |
| [`AGENTS.md`](AGENTS.md) | Rules and guardrails for humans and coding agents (`CLAUDE.md` is a symlink) |
| [`AUDIT_MASTER.md`](AUDIT_MASTER.md) | Static code audit findings and patch roadmap |
| [`ROADMAP.md`](ROADMAP.md) | Priority (P1–P3) for remaining audit items, structural fixes, and live-trading guardrails |
| [`docs/research/README.md`](docs/research/README.md) | Research index, forward gate, closed hypotheses |
| [`docs/adr/`](docs/adr/README.md) | Architecture decision records (ADRs) |
| [`docs/mcp/README.md`](docs/mcp/README.md) | MCP tools guide |
| [`PLAN.md`](PLAN.md) | Original migration plan (historical; may be out of date) |

## Sibling repositories

| Repo | Role |
|---|---|
| [`krx-news-client`](https://github.com/younghwan91/krx-news-client) | Toss/DART news scraping client library |
| [`kiwoom-client`](https://github.com/younghwan91/kiwoom-client) | Kiwoom Securities REST API client |
| [`krx-quant-core`](https://github.com/younghwan91/krx-quant-core) | KRX market rules, costs, risk gate, execution constants |
| [`quant-airflow`](https://github.com/younghwan91/quant-airflow) | Batch ingestion into TimescaleDB, read here |
| [`swing-it`](https://github.com/younghwan91/swing-it) | KOSPI/KOSDAQ swing research, no live trading |

## Tools by the same author

| Repo | One line |
|---|---|
| [`fin-checkup`](https://github.com/younghwan91/fin-checkup) | MCP server that shows Korean listed-company financials as traffic lights from DART filings |
| [`scalp-it`](https://github.com/younghwan91/scalp-it) | Scalping research and execution repo sharing the same account |

## Contributing

Open an issue on [GitHub Issues](https://github.com/younghwan91/daytrade-it/issues) for bugs or suggestions. Before opening a pull request, please verify `uv run pytest tests/unit --no-cov -q` and `uv run ruff check .` pass locally.

## License

[MIT](LICENSE)
