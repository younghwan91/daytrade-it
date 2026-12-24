# daytrade-it Guide

[← Back to README](../README.en.md) · [한국어](guide.md)

## Contents

- [Full setup](#full-setup)
- [Architecture](#architecture)
- [Directory layout](#directory-layout)
- [Configuration](#configuration)
- [Testing](#testing)

## Full setup

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), and Docker.

```bash
git clone https://github.com/younghwan91/daytrade-it.git
cd daytrade-it

uv sync --extra dev
cp docker/.env.example docker/.env   # set the DB password
cp .env.example .env                 # DB DSN with the same password, API keys
set -a; . ./.env; set +a             # .env is not loaded automatically

docker compose -f docker/docker-compose.yml up -d   # TimescaleDB / Redis
uv run alembic upgrade head
uv run uvicorn daytrade_it.interfaces.api.main:app --reload   # Swagger UI at /docs
```

The `gptq` CLI is a leftover skeleton: it prints placeholder text and neither queries nor trades.

## Architecture

```
src/daytrade_it/
├── domain/          # entities, value objects, services (RiskGate, RiskManager, costs, ticks)
├── application/     # commands/queries/handlers, signals, trading, replay, news
├── infrastructure/  # external integrations (Toss, DART, Anthropic, quant-airflow DB), brokers, persistence
├── interfaces/      # api (FastAPI), cli (Typer), mcp
└── shared/          # settings, logging, errors
```

Every entry order must pass `RiskManager.validate_trade()` before it reaches the broker. Exits and add-ons (off by default) do not go through it, because exits must still run while trading is stopped. On buy entries, the risk gate checks material disclosures for the ticker over the past 7 days and blocks entry if the data file is missing or stale.

Origin: redeveloped for Korean equities from the retired US equities system `gpt-quant-v2`.

## Directory layout

```
├── scripts/
│   ├── news_signal_daemon.sh    cron launcher (loads env, restart loop until 15:30)
│   ├── news_signal_poller.py    live entry point: news poll → judge → signal → order/exit
│   ├── preopen_check.sh         08:45 pre-open check (read-only)
│   ├── eval/                    forward gate, replay parity, costs, research scripts
│   └── research/                nightly smoke tests, dataset builder
├── src/daytrade_it/
│   ├── domain/                  entities, value objects, services (incl. krx-quant-core re-exports)
│   ├── application/             signals, news, trading (AutoTrader), replay, research
│   ├── infrastructure/          brokers (Kiwoom, paper, sim), external (Anthropic, Toss, kr_quant), persistence
│   ├── interfaces/              mcp (execute_trade order gate), api, cli
│   └── shared/                  settings, logging, errors, kill switch
├── tests/                       unit (mirrors src & scripts), integration, e2e (requires API server)
├── deploy/crontab.simnode       canonical production crontab
├── docs/                        research (index, pre-registrations), adr, mcp, spikes
└── data/                        runtime ledgers, judgments, locks (gitignored)
```

## Configuration

Settings split into `GPTQ_`-prefixed environment variables (`shared/config/settings.py`, `__` nesting delimiter) and variables read directly by the live poller. See `.env.example` and [`ARCHITECTURE.md` §5.4](../ARCHITECTURE.md#54-환경-변수-이름만) for the full list.

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | News judging (`claude-haiku-5-5`) key; required by poller |
| `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET` | — | Kiwoom REST auth; required by poller |
| `GPTQ_KIWOOM_IS_MOCK` | `true` | Use Kiwoom mock server (`false` for live) |
| `GPTQ_DATABASE_URL` | local gptquant | Signal store DB (`asyncpg`); required by poller |
| `KR_QUANT_DB` / `GPTQ_QUANT_AIRFLOW_DB_*` | — | Market data DB (read-only). Required by the poller. Filled by `quant-airflow`; not the Docker DB above. Entry checks also read `../scalp-it/data/dart.db`, which `scalp-it` builds |
| `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS` | `180` | Toss polling interval (production daemon uses `20`) |
| `DAYTRADE_NEWS_PREFILTER` | off | Title and ticker-count prefilter (production daemon enables) |

Inject credentials (Kiwoom keys/secrets, DART key, Anthropic key, DB DSNs) strictly via environment variables and never commit a populated `.env`. The Kiwoom mock-trading flag is enabled by default.

Trading caps (1 share per ticker, 5 concurrent tickers, 10 trades/day, 09:00:30–14:30 entries, 15:00 exit, +3% chase block) are code constants rather than settings (`application/trading/auto_trader.py` `TradingLimits`, `application/signals/entry_filter.py`).

## Testing

```bash
uv run pytest tests/unit tests/integration --no-cov -q
uv run ruff check src tests
```

Some tests in `tests/integration/` require a `quant-airflow` DB connection and skip automatically when unavailable. `tests/e2e/` requires a running API server (`E2E_BASE_URL`, default `http://localhost:8000`).
