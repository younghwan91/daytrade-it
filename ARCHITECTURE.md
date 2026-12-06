# daytrade-it 아키텍처

> 기준 커밋 `a5f240c` (2026-12-06). 경로는 레포 루트 기준, `path:line` 은 이 커밋의 줄 번호다.
> 운영 규칙·금지 사항은 [`AGENTS.md`](AGENTS.md), 정적 감사 결과는 [`AUDIT_MASTER.md`](AUDIT_MASTER.md),
> 연구 결론은 [`docs/research/README.md`](docs/research/README.md).

## 0. 한눈에

- **실매매(현재 종이매매) 경로는 패키지가 아니라 스크립트가 진입점이다.** 크론(`deploy/crontab.simnode`) →
  `scripts/news_signal_daemon.sh` → `scripts/news_signal_poller.py`(`:72` 에서 `src` 를 `sys.path` 에 넣는다).
- 실제로 이 경로가 쓰는 코드는 `application/{signals,news,trading}`, `infrastructure/{brokers,external,persistence}`,
  `interfaces/mcp/tools.py::execute_trade`, `shared/{killswitch,config,logging}` 뿐이다.
- 나머지(FastAPI 라우터, `gptq` CLI, MCP stdio 서버, websocket, Redis messaging, `application/{handlers,ml,bus,container,commands,queries}`,
  Polygon·Tiingo·OpenAI 클라이언트)는 미국 시스템 `gpt-quant-v2` 에서 물려받은 골격이고 라이브 호출자가 없다.
  예외: `application/handlers/backtest.py` 는 MCP `backtest` 도구와 18:30 nightly 가 쓴다.
- 데몬은 지금 `--execute --paper` 로 돈다(`scripts/news_signal_daemon.sh:101`). 종이 모드는 gptquant DB 에 쓰지 않는다
  (`scripts/news_signal_poller.py:490-493`).

## 1. 런타임 데이터 흐름 (평일, KST)

```
07:50  pull-all + cron-install ─ deploy/crontab.simnode 설치 (레포 밖 dotfiles)
08:45  preopen_check.sh ─ 자격증명·live_STOP·import·pytest·키움 읽기·DB·dart.db 신선도 점검 → data/preopen_check.log
08:55  news_signal_daemon.sh ─ flock(data/news_signal_daemon.lock) → env 적재 → 15:30 까지 재시작 루프
         └─ news_signal_poller.py --stop-at 15:20 --exits-until 15:30 --execute --paper
              입력        Toss 뉴스(krx_news_client.TossScraper) ─ 20초 간격
              ↓ 필터      stale·종목마스터 → JudgmentLog 중복 → mention_prefilter → trading_signals/메모리 중복
              ↓ 판정      AnthropicClient.score_article (claude-haiku-5-5, system 캐싱, thinking off)
              ↓ 후보      build_entry_candidate → SignalGenerator + no-chase(전일 정규장 종가, +3% 초과 거절)
              ↓ 진입      rank_batch → AutoTrader.enter → execute_trade(킬스위치·밴드·DART 게이트·RiskManager) → 1주 지정가
              ↓ 관리      30초 tick: 체결 폴링, 5분 TTL 취소, VWAP 이탈 조기청산
              ↓ 청산      15:00 flatten → 매도 지정가(bid×(1−d), 1분마다 재호가)
              저장        data/auto_trader[_paper]/<date>.jsonl, data/news_judgments[_paper]/<date>.jsonl,
                          data/toss_detail/<date>/<id>.json
15:40  pkill -f news_signal_poller.py (안전망)
15:50  scripts/eval/forward_gate.py ─ 장부 → G1–G7 게이트 → data/eval/forward_gate/{latest.md,latest.json,<date>.md}
18:30  kqc nightly ─ research/nightly.toml → scripts/research/backtest_smoke.py → BacktestHandler
16:30  (레포 밖) ~/git/daytrade-it-rlnews 의 Toss 일별 수집
```

### 1.1 단계별 상세

| 단계 | 위치 | 내용 |
|---|---|---|
| 프리오픈 | `scripts/preopen_check.sh` | 읽기 전용. 자격증명과 `live_STOP`·`--paper` 정합(`:57-68`), `tools._LIVE_TRADE_QUANTITY==1`·밴드·킬스위치 경로 정적 확인(`:89-97`), 전체 pytest 와 실패 31건 기준선(`:109-123`), 키움 실조회(`:127-157`), 보유 대조(보고만), Anthropic 키·kr_quant·gptquant 쓰기 가능 확인(`:240-275`), `dart.db` 신선도(`:284-300`) |
| 기동 | `scripts/news_signal_daemon.sh:24-105` | `flock` → `../quant-airflow/.env` 의 키움·Anthropic 키, `./.env` 의 `GPTQ_DATABASE_URL`, `KR_QUANT_DB` 를 `GPTQ_QUANT_AIRFLOW_DB_*` 로 분해 → `GPTQ_KIWOOM_IS_MOCK=false`, `DAYTRADE_NEWS_PREFILTER=1`, Toss 간격 20초 |
| 락 | `news_signal_poller.py:577-604` | `main` → `parse_args`(`--paper` 와 `--confirm-real` 동시 사용 거부) → `run` 이 core `InstanceLock` 획득(`data/auto_trader_paper/poller.lock` 또는 `data/auto_trader/poller.lock`) → `_run_locked` |
| 클라이언트 | `news_signal_poller.py:659-721` | `DatabaseManager(GPTQ_DATABASE_URL)`, `KiwoomAPI` → `KiwoomBroker.connect`, `QuantAirflowDBClient(statement_timeout_s=30)`, `SignalGenerator(min_confidence=0)`, 종목마스터·전일 세션 확인, `log_no_chase_basis`, 09:00:30 까지 대기 |
| 트레이더 | `news_signal_poller.py:736-750` | 종이: `tools._KILL_SWITCH_PATH = data/paper_STOP` 로 교체, `AutoTrader(CorePaperBroker(broker), data/auto_trader_paper, live=True)`. 실매매: `AutoTrader(broker, data/auto_trader, live=confirm_real)` |
| 메인 루프 | `news_signal_poller.py:772-842` | 30초 tick(`MANAGE_TICK_SECONDS`): `trader.manage()` → 핀 갱신 → 킬스위치 확인 → `poll_interval` 마다 `TossNewsClient.poll_once()` → `process_article` → `enter_batch` |
| 판정 | `infrastructure/external/anthropic_client.py:354` | `build_prompt` → httpx POST `/v1/messages`(30초) → `parse_features` → `ArticleFeatures.score()` → `to_sentiment()`(score > `SIGNAL_THRESHOLD=0.15` 이면 BULLISH). 스키마 오류는 최대 3회 시도. 연속 10회 실패면 stop 파일을 쓴다(poller `:390-406`) |
| 후보 | `application/signals/news_entry.py:56` | 강세만 → `SignalGenerator.generate_from_news` → `generate_no_chase_confirmation`(`entry_filter.py:104`, `MAX_PRE_ENTRY_MOVE=3%`) → `combine_signals` |
| 진입 | `application/trading/auto_trader.py:505` | BUY 만, 09:00:30–14:30, 종목당 하루 1회, 하루 10회, 사용자 기존 보유 종목 제외, 동시 보유 5종목, 호가 ≤ 40만원, 예수금 ≥ 호가×1.01 → `execute_trade` |
| 주문 게이트 | `interfaces/mcp/tools.py:884` | 킬스위치 → LIMIT 만 → 신호 만료 → ±3% 밴드 → 중복 보유 → DART 중대공시(`../scalp-it/data/dart.db`, fail-closed) → `RiskManager.validate_trade`(core `RiskGate`) → 수량 1 강제 → `broker.place_order` |
| 브로커 | `infrastructure/brokers/kiwoom_broker.py` | 주문 kt10000/kt10001, 취소 kt10003, 호가 ka10004, 분봉 ka10080, 잔고 kt00018, 예수금 kt00001, 미체결 ka10075. `disconnect` 는 토큰을 revoke 하지 않는다(scalp-it 과 토큰 공유). 종이: `CorePaperBroker` 가 실호가로 core `PaperBroker` 체결(시작 현금 1천만원) |
| 장부 | `auto_trader.py:432` | `_record` 가 JSONL 로 `baseline`·`entry_*`·`fill`·`exit_*`·`add_on_*`·`overnight_positions` 를 남긴다. 재시작 시 `_ensure_day` 가 재생 |
| 청산 | `auto_trader.py:933-981` | 15:00 `flatten` → 미체결 진입 취소 → `_own_holdings`(보유 − 기준 보유) → `_exit_or_retry` → `_sell`: bid×(1 − min(0.5%·시도, 2%)) 지정가. **청산·불타기 주문은 `execute_trade` 를 거치지 않는다**(킬스위치·RiskManager 미적용, 의도: 정지 중에도 청산은 해야 한다) |
| 종료 | `news_signal_poller.py:847-855` | `report_leftovers` → `overnight_positions`, `broker.disconnect()`, `engine.dispose()` |

## 2. 계층 구조

| 패키지 | 역할 | 라이브 사용 |
|---|---|---|
| `domain/entities` | Pydantic 엔티티 `NewsArticle`, `TradingSignal`, `Trade`, `Position`, `Stock` | 예 |
| `domain/value_objects` | `Ticker`, `Price`, `Percentage`, `Confidence`, `Sentiment`, `Volume` | 예 |
| `domain/events` | 도메인 이벤트 | 아니오(골격 버스만) |
| `domain/services` | `SignalGenerator`, `RiskManager`, `TradingStrategy`, `krx_session`; core 재수출 `risk_gate`·`cost_model`·`tick_size` | 예 |
| `application/signals` | `entry_filter`(no-chase, 전일 정규장 종가), `news_entry`(라이브·리플레이 공용 후보 생성) | 예 |
| `application/news` | `mention_prefilter`(env 로 켬) | 예 |
| `application/trading` | `auto_trader`(`AutoTrader`, `TradingLimits`, `rank_batch`, 청산 규칙, JSONL 장부) | 예 |
| `application/replay` | `day_replay`(SimBroker 위에서 라이브 루프를 시간 이동 재생), `events`, `prev_close` | 연구 |
| `application/research` | `forward_gate`(G1–G7 순수 함수) | 15:50 크론 |
| `application/handlers` | `backtest`(core `run_replay`); 레거시 `news_analysis`·`signal_generation`·`trade_execution` | backtest 만 |
| `application/ml` | XGBoost·MLflow·Optuna | 아니오 |
| `application/{bus,container,middleware,base,commands,queries}` | CQRS·DI 골격 | 아니오 |
| `infrastructure/brokers` | `BrokerInterface`+DTO(`base.py`), `KiwoomBroker`, `CorePaperBroker`, `SimBroker`(리플레이), `PaperBroker`(레거시), `factory` | 예 |
| `infrastructure/external` | `anthropic_client`, `toss_news_client`, `quant_airflow_db_client`, `dart_disclosure_db`(재수출); 레거시 `news_poller`·`dart_client`·`openai_client`·`polygon_client`·`tiingo_client`·`prompts` | 앞 4개 |
| `infrastructure/persistence` | SQLAlchemy async 모델(5 테이블), 저장소, `UnitOfWork`, `DatabaseManager` | `trading_signals` 만 |
| `infrastructure/messaging` | Redis 캐시·pub/sub·신호 큐 | 아니오 |
| `interfaces/mcp` | `tools.py`(도구 12개, `execute_trade` 가 라이브 주문 게이트), `mcp_server.py`(JSON-RPC stdio) | `execute_trade` 만 |
| `interfaces/api` | FastAPI 앱·라우터(본문 TODO) | 아니오 |
| `interfaces/cli` | Typer `gptq`(자리표시 명령) | 아니오 |
| `interfaces/websocket` | `/ws`, Redis 이벤트 브리지(마운트 안 됨) | 아니오 |
| `shared` | `config`(pydantic-settings), `errors`, `logging`(structlog), `killswitch`, `runtime_host`(core 재수출) | 예 |

### 2.1 계층 의존 (import 기준)

```
domain          → domain, krx_quant_core{costs,market,risk}
application     → application, domain, infrastructure, shared, krx_quant_core, interfaces (!)
infrastructure  → infrastructure, domain, shared, krx_quant_core, kiwoom_client, krx_news_client
interfaces      → interfaces, application, domain, infrastructure, shared, krx_quant_core.runtime
shared          → shared, krx_quant_core{risk,runtime}
scripts/*.py    → 모든 계층 (라이브 진입점이 패키지 밖에 있다)
```

알려진 계층 위반 (수정하려면 별도 설계가 필요하다 — 라이브 경로라서 이 문서에서는 기록만 한다):

1. **application → interfaces.** `auto_trader.py:378,387,562` 가 `interfaces.mcp.tools` 의 `execute_trade`·`MCPToolContext`·
   `_KILL_SWITCH_PATH`·`_DART_DB_PATH` 를 가져온다. `day_replay.py:216-245` 와 `news_signal_poller.py:738` 은 이 모듈 전역을
   덮어쓴다. 안전에 중요한 경로가 interfaces 계층의 가변 전역이다.
2. **application → infrastructure 구체 클래스.** 브로커 포트가 `infrastructure/brokers/base.py` 에 있고, `news_entry.py:20` 이
   `anthropic_client` 의 `ArticleFeatures` 를, `entry_filter.py:45` 가 `QuantAirflowDBClient` 타입을 가져온다(ADR-001 과 다르다).
3. **업무 규칙이 infrastructure 에 있다.** v2 점수 규칙(`ArticleFeatures.score`, `SIGNAL_THRESHOLD`)이
   `anthropic_client.py:95-150` 에 있고 `scripts/eval/forward_gate.py:42` 가 거기서 임계값을 가져온다.
4. domain 이 `krx_quant_core` 에 의존한다(레포 정책상 허용).

## 3. 호출 그래프

```
news_signal_poller.main → run (InstanceLock) → _run_locked
├─ KiwoomBroker.connect / QuantAirflowDBClient.get_stock_master, get_adjusted_daily_bars
├─ log_no_chase_basis → QuantAirflowDBClient.get_regular_session_close
├─ AutoTrader(CorePaperBroker(KiwoomBroker) | KiwoomBroker)
└─ 30초마다, max(stop_at, exits_until) 까지
   ├─ AutoTrader.manage
   ├─ _pin_for_tick_collection / _sweep_tick_pins   (~/git/scalp-it/data/collect_pins_extra.txt)
   ├─ stop_file_active(live_STOP | paper_STOP) → 켜져 있으면 뉴스 단계 생략
   └─ TossNewsClient.poll_once → process_article
      ├─ fetch_article_detail → data/toss_detail/…; extract_full_body
      └─ process_pair (종목마다)
         ├─ JudgmentLog.seen / mention_prefilter.skip_reason
         ├─ 중복: UnitOfWork 로 TradingSignalModel 조회 | paper_seen
         ├─ AnthropicClient.score_article
         ├─ JudgmentLog.append
         └─ build_entry_candidate → (UoW.signals.add | 메모리) → pending
      enter_batch → rank_batch → AutoTrader.enter
   finally: report_leftovers; broker.disconnect; engine.dispose
```

```
AutoTrader.enter
├─ 시간창·상한·_ensure_baseline(get_positions, get_account)·_open_position_count
├─ broker.get_quote / get_account (현금 확인)
└─ MCPToolContext.set_instance(_SignalLookup, broker, RiskManager(max_position_value=100k))
   └─ execute_trade
      ├─ _kill_switch_active → stop_file_active(_KILL_SWITCH_PATH)
      ├─ signal_repository.get_by_id / is_expired
      ├─ broker.get_quote (±3% 밴드) / get_positions (중복·공매도 금지)
      ├─ DartDisclosureDB(_DART_DB_PATH).hard_disclosure (매수, fail-closed)
      ├─ RiskManager.validate_trade → RiskGate (core)
      └─ broker.place_order(Order qty=1 LIMIT)
   → entry_submitted | entry_refused (ValueError) | entry_unknown (기타 예외)
```

```
AutoTrader.manage
├─ _poll_fills → get_order_status → _record_fill_if_done
├─ TTL: _cancel_entry / _cancel_add_on → cancel_order
├─ 15:00 전: _early_exits → get_minute_bars → vwap_exit_hit → _sell
└─ 15:00 이후: flatten → 취소 → _own_holdings → _exit_or_retry → _sell (SELL LIMIT bid×(1−d))
```

```
scripts/eval/replay_parity.main (require_backtest_host: simnode 전용)
├─ 날짜마다 load_events(data/eval/replay_events/<d>.jsonl), load_live_ledger(data/auto_trader/<d>.jsonl)
├─ prepare_day → 세션 분봉, frozen_prev_closes(data/eval/prev_close), SimBroker
└─ day_replay.replay_day → time_machine 으로 라이브 루프 재생 (manage / build_entry_candidate / rank_batch→enter)
   → match_decisions / divergences → data/eval/replay_work/<d>-<uuid>/result.json
```

## 4. 인터페이스

| 종류 | 위치 | 상태 |
|---|---|---|
| `gptq` CLI | `interfaces/cli/main.py` (`pyproject.toml [project.scripts]`) | `analyze`·`signals`·`backtest`·`trade`·`portfolio`·`status`·`version`. 모두 문자열만 출력하는 자리표시 |
| FastAPI | `interfaces/api/main.py:373` | `GET /health`, `/api/v1/{signals,trades,portfolio,news}` 마운트(본문 TODO). `routers/models.py`, websocket `/ws` 는 마운트 안 됨 |
| MCP | `interfaces/mcp/tools.py`, `mcp_server.py` | 도구 12개: `analyze_ticker`, `get_news`(NotImplemented), `get_price_history`(NotImplemented), `get_signals`, `execute_trade`, `close_position`, `get_portfolio`, `get_trade_history`, `backtest`, `get_system_status`, `train_model`, `list_models`. 라이브는 `execute_trade` 를 프로세스 안에서만 쓴다 |
| 프런트엔드 | `frontend/` (Vite, `/api` → `:8000` 프록시) | `/api/signals` 등을 부르지만 백엔드는 `/api/v1/...` 라 맞지 않는다 |

## 5. 명세표

### 5.1 외부 API

| API | 클라이언트 | 인증 env | 타임아웃·재시도 |
|---|---|---|---|
| Anthropic Messages | `infrastructure/external/anthropic_client.py:318` (SDK 아닌 raw httpx) | `ANTHROPIC_API_KEY` | 30초, HTTP 재시도 없음, 스키마 오류 최대 3회, 연속 10회 실패 시 stop 파일 |
| Toss 뉴스 | `toss_news_client.py` → `krx_news_client.TossScraper` | 없음 | 폴링 간격 `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS`(기본 180, 데몬 20). 실패하면 다음 간격에 재시도 |
| Toss 기사 본문 | `toss_news_client.fetch_article_detail` | 없음 | httpx 15초, 실패 시 None |
| 키움 REST | `brokers/kiwoom_broker.py` → `kiwoom_client.KiwoomAPI` | `KIWOOM_APP_KEY`/`KIWOOM_APP_SECRET`(poller), `GPTQ_KIWOOM_*`(settings), `GPTQ_KIWOOM_IS_MOCK` | kiwoom-client 내부. 토큰 revoke 금지 |
| DART 게이트 | `dart_disclosure_db.py` → `krx_quant_core.risk.dart_db` (sqlite `../scalp-it/data/dart.db`) | — | 파일 없음·오래됨이면 진입 거부(fail-closed) |
| OpenDART·OpenAI·Polygon·Tiingo | `dart_client.py`, `openai_client.py`, `polygon_client.py`, `tiingo_client.py` | `GPTQ_KRX_NEWS_DART_API_KEY`, `GPTQ_OPENAI_API_KEY` 등 | 레거시, 라이브 미사용 |

### 5.2 데이터베이스

| 저장소 | 연결 | 읽기 | 쓰기 |
|---|---|---|---|
| kr_quant (quant-airflow TimescaleDB, simnode 프라이머리) | `KR_QUANT_DB` 또는 `GPTQ_QUANT_AIRFLOW_DB_*` → `QuantAirflowDBClient`(psycopg2, connect 5초, statement_timeout 선택) | `daily_bars_adjusted`, `minute_bars`, `stocks`, `supply_demand`, `sector_index`, `earnings`, `earnings_disclosures`, `consensus`, `news_judgments`; 스크립트는 `news_articles`, `news_article_tickers` | 이 레포는 쓰지 않는다 |
| gptquant (앱 DB) | `GPTQ_DATABASE_URL`(asyncpg) → `DatabaseManager`/`UnitOfWork`; `alembic/env.py:33` | poller 중복 확인 `trading_signals`, preopen | poller 가 실매매·dry-run 일 때만 `trading_signals` 에 쓴다. `news_articles`·`trades`·`positions`·`price_bars` 는 라이브가 쓰지 않는다 |
| TimescaleDB + Redis (docker) | `docker/docker-compose.yml` | FastAPI lifespan, messaging·websocket 골격 | 운영 미사용 |
| `dart.db` (sqlite) | `tools._DART_DB_PATH = ../scalp-it/data/dart.db` | `execute_trade`, `AutoTrader`, preopen, 리플레이 | scalp-it 08:40 크론 |

데이터 함정(애프터마켓이 섞인 일봉, `minute_bars.ts` 는 시간대 없는 KST, `trade_value` 백만원 단위 등)은 [`AGENTS.md`](AGENTS.md) "데이터 함정" 절을 본다.

### 5.3 로컬 파일 (레포 루트 기준. 데몬과 크론이 루트로 `cd` 한다)

| 경로 | 쓰는 곳 | 읽는 곳 |
|---|---|---|
| `data/live_STOP` | 사람; 실매매 모드에서 판정 연속 실패 시 poller | `shared/killswitch.stop_file_active`, `tools._KILL_SWITCH_PATH`, preopen |
| `data/paper_STOP` | 종이 모드 판정 연속 실패 시 poller | 종이 모드 poller·`execute_trade` |
| `data/news_signal_daemon.lock` | 데몬 `flock` | 데몬 |
| `data/auto_trader[_paper]/poller.lock` | poller `InstanceLock` | poller |
| `data/auto_trader[_paper]/<date>.jsonl` | `AutoTrader._record` | `_ensure_day`, `forward_gate.py`, `replay_parity.py` |
| `data/news_judgments[_paper]/<date>.jsonl` | `JudgmentLog.append` | `forward_gate` 무작위 대조군, `build_replay_events.py` |
| `data/toss_detail/<date>/<id>.json` | `process_article` | 연구 |
| `~/git/scalp-it/data/collect_pins_extra.txt` | `_pin_for_tick_collection` | scalp-it 수집기 |
| `data/eval/forward_gate/` (`latest.{json,md}`, `<date>.md`, `regular_close/`) | `scripts/eval/forward_gate.py` | 사람, 게이트 판정 |
| `data/eval/{replay_events,prev_close,replay_work}/` | `build_replay_events.py`, `replay_parity.py` | `replay_parity.py` |
| `data/{news_signal_daemon,preopen_check,nightly}.log` | 크론 리다이렉트 | `build_replay_events.py`(데몬 로그) |
| `research/runs/<label>/RUNS.jsonl` | MCP `backtest`(core `start_run`, `KQC_RUNS_ROOT` 로 변경 가능) | 연구 |

### 5.4 환경 변수 (이름만)

직접 읽는 변수. 라이브 경로(poller·`anthropic_client`·`mention_prefilter`·`mcp_server`·alembic)는
`shared/config/runtime_env.py` 의 클래스로 읽는다(이름·기본값·파싱 규칙, ADR-007):

| 변수 | 읽는 곳 | 용도 | 필수 |
|---|---|---|---|
| `ANTHROPIC_API_KEY` | `anthropic_client.py`(`AnthropicEnv`), `scripts/eval/eval_news_prompts.py:308` | LLM 판정 | poller 필수 |
| `GPTQ_DATABASE_URL` | poller `_run_locked`(`GptqDatabaseEnv`, 없으면 ValidationError), alembic(`MigrationDatabaseEnv`), settings | gptquant DSN | poller 필수(`--paper` 도) |
| `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET` | poller `_run_locked`(`KiwoomEnv`) | 키움 인증 | poller 필수 |
| `GPTQ_KIWOOM_IS_MOCK` | poller(`KiwoomEnv`, `"false"` 가 아니면 모의), preopen | 실서버/모의 | 데몬이 false 로 설정 |
| `DAYTRADE_NEWS_PREFILTER`, `DAYTRADE_NEWS_PREFILTER_MAX_CODES`, `DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES` | `application/news/mention_prefilter.py`(`NewsPrefilterEnv`, 호출 시) | 프리필터 | 기본 꺼짐/11/5, 데몬이 켬 |
| `DAYTRADE_NEWS_V4_SHADOW` | poller(`NewsShadowEnv`, import 시) | v4 그림자 판정 | 기본 꺼짐 |
| `KR_QUANT_DB` | `scripts/eval/forward_gate.py:51`, `replay_parity.py`, `build_replay_events.py`, `scripts/research/*` 등 | kr_quant DSN | 해당 스크립트 필수 |
| `KQC_RUNS_ROOT` | krx-quant-core | 실행 장부 루트 | 선택 |
| `E2E_BASE_URL` | `tests/e2e` | e2e 대상 | 선택 |

pydantic-settings(`shared/config/settings.py`, 루트 `Settings` 가 `.env` 를 읽고 중첩 구분자는 `__`):

| 접두사 | 필드 (기본값) |
|---|---|
| `GPTQ_DATABASE_` | `URL`, `ECHO`(false), `POOL_SIZE`(5), `POOL_OVERFLOW`(10), `POOL_TIMEOUT`(30) |
| `GPTQ_REDIS_` | `URL`, `MAX_CONNECTIONS`(10), `SOCKET_TIMEOUT`(5), `SOCKET_CONNECT_TIMEOUT`(5) |
| `GPTQ_KRX_NEWS_` | `DART_API_KEY`, `TOSS_POLL_INTERVAL_SECONDS`(180), `DART_POLL_INTERVAL_SECONDS`(300), `TOSS_FAILURE_THRESHOLD`(3), `CIRCUIT_RESET_SECONDS`(600) |
| `GPTQ_QUANT_AIRFLOW_DB_` | `HOST`, `PORT`(5432), `DBNAME`(kr_quant), `USER`(kr_quant), `PASSWORD`, `CONNECT_TIMEOUT`(5) |
| `GPTQ_TRADING_` | `WINDOW_START`(09:00), `WINDOW_END`(15:30), `MAX_POSITION_SIZE`, `MIN_RISK_REWARD`, `MAX_DAILY_LOSS`, `POSITION_RISK_PERCENT`, `MIN_SIGNAL_CONFIDENCE`, `MIN_SENTIMENT_SCORE` — 라이브 사용처 없음 |
| `GPTQ_` (broker) | `BROKER_TYPE`(paper), `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET`, `KIWOOM_ACCOUNT_NO`, `KIWOOM_IS_MOCK`(true); 레거시 `ALPACA_*` |
| `GPTQ_OPENAI_` | 레거시 `API_KEY`, `MODEL`, `TEMPERATURE`, `MAX_TOKENS`, `TIMEOUT` |
| `GPTQ_` (server·log·ML·security·root) | `HOST`, `PORT`, `WORKERS`, `DEBUG`, `RELOAD`; `LOG_LEVEL`, `LOG_FORMAT`, `LOG_FILE`; `MLFLOW_TRACKING_URI`, `MODEL_REGISTRY_PATH`; `SECRET_KEY`, `CORS_ORIGINS`, `ALLOWED_HOSTS`; `ENV`, `APP_NAME` | <!-- pragma: allowlist secret -->

셸·크론 전용: 데몬은 `../quant-airflow/.env`(키움·Anthropic 키, `KR_QUANT_DB`)와 `./.env`(`GPTQ_DATABASE_URL`)를 읽는다.
18:30 크론은 `../quant-airflow/.env` 전체를 export 한다. `docker-compose.yml` 은 `POSTGRES_*`, `REDIS_*` 를 읽는다.

## 6. 외부 패키지

| 패키지 | 핀 | 쓰는 곳 |
|---|---|---|
| `krx-quant-core` | `==0.7.0` | 비용·호가·리스크 게이트·세션 경계·킬스위치·호스트 가드·`InstanceLock`·종이 체결·`run_replay`·`kqc nightly` |
| `kiwoom-client` | `>=0.4.0` | `kiwoom_broker.py`, `brokers/factory.py`, poller, preopen |
| `krx-news-client` | `>=0.4.0` | `toss_news_client.py`, `dart_client.py`, `news_poller.py` |
| `httpx` | | Anthropic 판정, Toss 본문, 레거시 클라이언트 |
| `psycopg2-binary` | | `quant_airflow_db_client`, 평가 스크립트 |
| `sqlalchemy[asyncio]`, `asyncpg`, `alembic` | | `infrastructure/persistence`, poller |
| `time-machine` | | `application/replay/day_replay.py` |
| `pydantic`, `pydantic-settings`, `structlog` | | 엔티티, 설정, 로깅 |
| `fastapi`, `uvicorn`, `websockets`, `typer`, `redis`, `xgboost`, `scikit-learn`, `mlflow`, `optuna`, `polygon-api-client`, `aiohttp`, `tenacity`, `orjson` | | 골격·레거시 (라이브 경로 아님) |

## 7. 문서와 코드가 어긋난 곳

- `docs/guide.md:22` 는 모든 주문이 `RiskManager.validate_trade()` 를 거친다고 쓰지만, 청산(`auto_trader.py:981`)과 불타기(`:832`)는 `broker.place_order` 를 직접 부른다.
- 데몬 헤더·크론 주석은 "동시 2종목"이지만 `TradingLimits.max_open_positions` 는 5다(`auto_trader.py:101`).
- poller 독스트링(`:41`)은 종이 모드가 크론에 없다고 하지만 크론은 `--paper` 로 돈다.
- `docs/mcp/README.md` 는 `gpt_quant_v2.*` 경로와 도구 10개를 적는다. 코드는 12개(`close_position`, `get_trade_history` 누락).
- CLAUDE.md 는 뉴스 원천을 "토스·DART" 라 하지만 라이브 poller 는 Toss 만 폴링한다. DART 는 `dart.db` 진입 게이트로만 들어온다.
- `application/research/forward_gate.py:31` 의 `ROUND_TRIP_TOLL_BP = 36.7` 은 리터럴이다(사전등록된 게이트 상수라 의도일 수 있다).
- `.env.example` 은 미국 시스템 시절 값(OpenAI·Alpaca·Eastern Time)이 남아 있고, `GPTQ_MAX_DAILY_LOSS` 등 6개는 `TRADING_` 접두사가 빠져 설정에 반영되지 않는다. `ANTHROPIC_API_KEY`·`KR_QUANT_DB`·`KIWOOM_APP_KEY`·`DAYTRADE_NEWS_*` 는 없다.
- 킬스위치 경로 `data/live_STOP` 은 작업 디렉터리 기준(`tools.py:866`)이고 락 경로는 레포 루트 기준이다. 데몬·크론이 루트로 `cd` 하므로 지금은 안전하다.
