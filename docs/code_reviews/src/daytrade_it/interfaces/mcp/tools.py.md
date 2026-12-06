# `src/daytrade_it/interfaces/mcp/tools.py`

> 기준 커밋 `a5f240c` · 1720줄 · 계층: interfaces · 실매매 경로: 예

## 역할
AI 에이전트용 MCP 도구 12개, 응답 모델 11개, 전역 도구 레지스트리, 서비스 컨텍스트 싱글턴(`MCPToolContext`)을 정의한다. 이름은 MCP 도구 모음이지만 실제 핵심 용도는 실매매·종이매매 주문 관문이다: `AutoTrader` 가 진입 주문을 `execute_trade` 로 보내고(`src/daytrade_it/application/trading/auto_trader.py:562`), 킬 스위치·DART DB 경로 전역(`_KILL_SWITCH_PATH`·`_DART_DB_PATH`)을 `AutoTrader`·폴러·리플레이·개장 전 점검이 함께 읽고 바꿔 끼운다(`auto_trader.py:381`, `auto_trader.py:389`, `scripts/news_signal_poller.py:738`, `src/daytrade_it/application/replay/day_replay.py:215-250`, `scripts/preopen_check.sh:88-91`). 나머지 도구(`analyze_ticker`·`get_signals`·`get_trade_history`·`train_model`·`list_models`)는 미국 시스템 gpt-quant-v2 에서 온 레거시로, Tiingo/OpenAI 기반이거나 존재하지 않는 리포지토리 메서드를 부르거나 고정값을 돌려준다(아래 심층 리뷰).

## 공개 API
### 응답 모델 (pydantic `BaseModel`)
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TickerAnalysis` | class | `ticker, name, exchange, current_price: Decimal, price_change_pct: float, sentiment, recent_news, signals, analysis_timestamp` (`tools.py:61-72`) | `analyze_ticker` 응답 |
| `Signal` | class | `id: UUID, ticker, direction, confidence, source, predicted_return/drawdown/risk_reward_ratio: float\|None, expires_at: datetime, created_at` (`tools.py:75-95`) | `get_signals` 응답 항목. `expires_at` 필수 |
| `TradeResult` | class | `trade_id: UUID, broker_order_id, signal_id, ticker, direction, quantity: int, price, total_value, status, executed_at` (`tools.py:98-119`) | `execute_trade`·`close_position` 응답. `trade_id` 는 주문번호의 uuid5 |
| `BacktestResult` | class | 수익률·샤프·MDD·거래수·승률 + `is_placeholder`(기본 False)·`strategy_is_placeholder`(기본 True) (`tools.py:122-202`) | `backtest` 응답 |
| `Portfolio` | class | `cash, total_value, positions: list[dict], unrealized_pnl, realized_pnl, updated_at` (`tools.py:205-213`) | `get_portfolio` 응답 |
| `SystemStatus` | class | `status, components, uptime_seconds, last_signal_at, last_trade_at` (`tools.py:216-223`) | `get_system_status` 응답 |
| `NewsItem` | class | `id, title, source, url, published_at, tickers, sentiment_*, key_points` (`tools.py:226-238`) | `get_news` 반환 타입(도구는 항상 raise) |
| `PriceBar` | class | `timestamp, open, high, low, close: Decimal, volume: int` (`tools.py:241-249`) | `get_price_history` 반환 타입(항상 raise) |
| `TradeHistoryItem` | class | `id, ticker, direction, quantity, entry_price, exit_price, realized_pnl, status, created_at, closed_at` (`tools.py:252-264`) | `get_trade_history` 응답 항목 |
| `ModelInfo` | class | `name, version, model_type, metrics, feature_count, created_at, is_active` (`tools.py:267-276`) | `list_models` 응답 항목 |
| `TrainingResult` | class | `model_name, model_version, metrics, training_duration_seconds, samples_used, created_at, is_placeholder` (`tools.py:279-303`) | `train_model` 응답 |

### MCP 도구 (`@mcp_tool` 로 `_tool_registry` 에 등록, 모두 `async`)
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `analyze_ticker` | MCP 도구 | `(ticker: str, include_news=True, include_signals=True, news_hours=24) -> TickerAnalysis` (`tools.py:498-631`) | 브로커 호가 → 없으면 Tiingo EOD 로 가격, Tiingo 뉴스 + OpenAI 감성, `signal_repository.find_active` 로 활성 신호. 모든 단계 예외 삼킴. `name`·`exchange` 는 항상 ticker·"UNKNOWN" (`tools.py:519-520`) |
| `get_news` | MCP 도구 | `(ticker, hours=24, limit=20, analyze_sentiment=True) -> list[NewsItem]` (`tools.py:634-667`) | 항상 `NotImplementedError` (토스·DART 미배선) |
| `get_price_history` | MCP 도구 | `(ticker, days=30, interval="daily") -> list[PriceBar]` (`tools.py:670-703`) | 항상 `NotImplementedError` |
| `get_signals` | MCP 도구 | `(min_confidence=0.7, ticker=None, direction=None, limit=20) -> list[Signal]` (`tools.py:706-767`) | `signal_repository.find_active(ticker=, min_confidence=)` 결과를 방향·개수로 거른다. 리포지토리 없으면 `[]`, 예외 삼킴 |
| `execute_trade` | MCP 도구 (실주문) | `(signal_id: str, quantity=None(무시), order_type="LIMIT", limit_price: float\|None=None) -> TradeResult` (`tools.py:880-1064`) | 1주 고정 지정가 주문. 관문 순서: 컨텍스트 확인 → 킬 스위치 → LIMIT 강제 → limit_price 필수 → 신호 조회·만료 → 호가 대비 ±3% 밴드 → 중복 진입/무보유 매도 거부 → (BUY 만) DART 하드 공시 → `RiskManager.validate_trade` → `broker.place_order` |
| `close_position` | MCP 도구 (실주문) | `(ticker: str, limit_price: float, quantity: int\|None=None) -> TradeResult` (`tools.py:1067-1150`) | 보유 수량 이내 지정가 SELL. 킬 스위치·가격 밴드·리스크 게이트 없음(청산이라 의도적, `tools.py:1085-1096`) |
| `get_portfolio` | MCP 도구 | `() -> Portfolio` (`tools.py:1153-1198`) | 브로커 계좌·포지션을 그대로 옮기고 미실현/실현 손익을 합산 |
| `get_trade_history` | MCP 도구 | `(ticker=None, status=None, limit=50) -> list[TradeHistoryItem]` (`tools.py:1201-1250`) | `trade_repository.find_by_filters` 호출(실제 리포지토리에 없음), 예외 삼킴 |
| `backtest` | MCP 도구 | `(strategy="news_momentum", tickers: list[str]\|None, start_date, end_date: "YYYY-MM-DD", initial_capital=100000, parameters=None) -> BacktestResult` (`tools.py:1294-1424`) | simnode 가드(`require_backtest_host`) 후 `BacktestHandler.handle` 실행, krx-quant-core `start_run` 으로 `RUNS.jsonl` 기록. 전략은 데모 거래량 모멘텀 스텁(`strategy_is_placeholder=True`) |
| `get_system_status` | MCP 도구 | `() -> SystemStatus` (`tools.py:1427-1506`) | 컴포넌트 주입 여부로 상태 문자열 조립. `krx_news_market_data` 는 항상 `not_wired` |
| `train_model` | MCP 도구 | `(model_name, tickers=None, lookback_days=365, optimize_hyperparams=True) -> TrainingResult` (`tools.py:1509-1559`) | `model_trainer` 필수, 고정 지표(accuracy 0.72 등)와 `is_placeholder=True` 반환 |
| `list_models` | MCP 도구 | `() -> list[ModelInfo]` (`tools.py:1562-1603`) | 모델 디렉터리의 `*/metadata.joblib` 을 `joblib.load` 로 읽는다 |

### 레지스트리·컨텍스트·내부 헬퍼
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `mcp_tool` | decorator | `(name, description) -> Callable` (`tools.py:315-340`) | 함수에 `_mcp_*` 속성을 달고 `_tool_registry[name]` 에 등록 |
| `get_tool_by_name` | function | `(name) -> Callable\|None` (`tools.py:343-346`) | 레지스트리 조회 |
| `get_mcp_tools` | function | `() -> list[dict]` (`tools.py:1611-1658`) | 모듈 `globals()` 에서 `_mcp_tool` 함수를 찾아 이름·설명·파라미터(이름/필수/타입/설명/기본값) 목록 생성 |
| `get_tool_schema` | function | `() -> dict` (`tools.py:1674-1684`) | `{"type":"object","tools":…,"version":"1.0.0"}` |
| `MCPToolContext` | class | `__init__(tiingo_client, openai_client, signal_repository, trade_repository, news_repository, position_repository, broker, model_trainer, settings, backtest_handler, risk_manager)`, `get_instance()`, `set_instance()`, `from_container()`, `update_last_signal_time()`, `update_last_trade_time()`, `uptime_seconds` (`tools.py:354-472`) | 도구가 쓰는 의존성 묶음, 클래스 속성 `_instance` 싱글턴 |
| `_trade_id_from_order_id` | function | `(order_id: str) -> UUID` (`tools.py:478-485`) | 키움 주문번호("0012345")를 uuid5 로. 예전 `UUID(order_id)` 예외 → 재시도 중복주문 버그 수정분 |
| `_LIVE_TRADE_QUANTITY` | 상수 | `1` (`tools.py:851`) | 주문 수량 상한(=고정값) |
| `_LIVE_TRADE_PRICE_BAND_PCT` | 상수 | `Decimal("0.03")` (`tools.py:861`) | 지정가-기준가 괴리 상한 |
| `_KILL_SWITCH_PATH` | 모듈 전역 | `Path("data/live_STOP")` (`tools.py:866`) | 폴러가 종이매매에서 `data/paper_STOP` 으로 바꿔 끼운다 |
| `_DART_DB_PATH` | 모듈 전역 | `Path("../scalp-it/data/dart.db")` (`tools.py:872`) | scalp-it 의 OpenDART 캐시. 리플레이가 스냅숏으로 바꿔 끼운다 |
| `_kill_switch_active`, `_default_risk_manager`, `_risk_manager_account_from_broker`, `_risk_manager_positions_from_broker`, `_default_backtest_handler`, `_backtest_run_record`, `_get_type_name`, `_get_context` | 내부 함수 | (`tools.py:875`, `770`, `783`, `806`, `1253`, `1271`, `1661`, `488`) | 각 도구의 지연 생성·형 변환 헬퍼 |

## 데이터 흐름
- **입력**:
  - 실매매/종이매매: `AutoTrader` 가 `MCPToolContext(signal_repository=…, broker=…, risk_manager=RiskManager(RiskConfig(max_position_value=…)))` 를 `set_instance` 한 뒤 `execute_trade(signal_id, limit_price=…)` 를 부른다(`src/daytrade_it/application/trading/auto_trader.py:562-575`). 브로커는 `KiwoomBroker`(실) 또는 `CorePaperBroker`(`scripts/news_signal_poller.py:740-742`), 리플레이에서는 `SimBroker`(`day_replay.py:40-43`).
  - 모듈 전역 소비자: `auto_trader.py:381`(`_DART_DB_PATH`), `auto_trader.py:389`(`_KILL_SWITCH_PATH`), `scripts/news_signal_poller.py:738`(종이 스위치로 치환), `day_replay.py:215-250`(DART 스냅숏·가짜 스위치로 치환 후 복원), `scripts/preopen_check.sh:88-91`·`:277-281`(정적 단언·DART 조회).
  - MCP stdio: `mcp_server.py:448-458` 이 `get_tool_by_name` 으로 찾아 `**arguments` 로 호출. 단 `create_server` 는 broker·리포지토리를 주입하지 않으므로(`mcp_server.py:552-567`) 주문·조회 도구는 거기서 "must be configured" 로 실패한다.
  - 기타: `scripts/research/backtest_smoke.py:32`(`BacktestResult`), 테스트.
  - 단위: `limit_price` 는 원(float → `Decimal(str())`), `ticker` 는 6자리 KRX 코드 문자열, 날짜는 `YYYY-MM-DD` 문자열을 UTC 자정으로 해석(`tools.py:1351-1359`), 내부 타임스탬프는 `datetime.now(UTC)`.
- **처리** (`execute_trade`):
  1. `ctx.signal_repository`·`ctx.broker` 확인 (`tools.py:911-912`)
  2. `_kill_switch_active()` → `shared.killswitch.stop_file_active(_KILL_SWITCH_PATH)` 를 호출 시점에 평가 (`tools.py:875-877`, `914-915`)
  3. `order_type != "LIMIT"` 거부, `limit_price is None` 거부 (`tools.py:917-924`)
  4. `UUID(signal_id)` → `signal_repository.get_by_id` → 없거나 `is_expired` 면 거부 (`tools.py:927-935`)
  5. `broker.get_quote(ticker)` 의 `last_price or mid_price` 를 기준가로, 없으면 fail-closed; `|limit/ref - 1| > 0.03` 거부 (`tools.py:950-963`)
  6. `broker.get_positions()`(실패 시 fail-closed) → BUY 이고 보유 중이면 거부, SELL 이고 미보유면 거부 (`tools.py:975-991`)
  7. `risk_manager` 지연 생성 → 브로커 계좌·포지션을 도메인 타입으로 매핑(`daily_pnl=0` 고정, `tools.py:798-803`) (`tools.py:1002-1006`)
  8. BUY 면 `DartDisclosureDB(_DART_DB_PATH).hard_disclosure(ticker)`, `DisclosureDataUnavailable` 이면 fail-closed (`tools.py:1012-1024`)
  9. `risk_manager.validate_trade(signal, account, current_positions, sentiment=None, disclosure_type)` 거부 시 `ValueError` (`tools.py:1028-1036`)
  10. `Order(ticker, quantity=Decimal("1"), side, LIMIT, limit_price)` → `broker.place_order` (`tools.py:1039-1047`)
  11. `TradeResult` 조립: `trade_id = uuid5(주문번호)` 또는 주문번호가 없으면 신호 UUID, `price = filled_avg_price or 0` (`tools.py:1051-1064`)
- **처리** (`backtest`): 티커 필수 → 날짜 파싱 → `require_backtest_host()` → `BacktestHandler` 지연 생성(`QuantAirflowDBClient`) → `_backtest_run_record`(레포 `.git` 이 있을 때만 `start_run(label="mcp-backtest-<strategy>", allow_dirty=True)`) 안에서 `handler.handle(command)` 와 `run.log_result` → 지표를 float 로 옮겨 반환 (`tools.py:1343-1424`).
- **출력/부작용**: 키움/종이/시뮬 브로커 주문(`tools.py:1047`, `1131`), `research/runs/mcp-backtest-*/RUNS.jsonl`(krx-quant-core `start_run`, `tools.py:1285-1291`), 전역 `MCPToolContext._instance`·`ctx.risk_manager`·`ctx.backtest_handler` 지연 할당, `_last_signal_at`/`_last_trade_at` 갱신. 로그는 없다(이 모듈은 logger 를 쓰지 않는다).
- **외부 의존**: `krx_quant_core.runtime`(`DataSpec`, `Run`, `start_run`), pydantic, `joblib`(`list_models`), 지연 임포트로 `domain.services.risk_manager`, `infrastructure.brokers.base`, `infrastructure.external.dart_disclosure_db`, `application.handlers.backtest`, `infrastructure.external.quant_airflow_db_client`. 상대 경로 `data/live_STOP`·`../scalp-it/data/dart.db` 는 프로세스 cwd 기준이다. 설정 필드 `ctx.settings.ml.model_dir`(존재하지 않음, 아래 #4).

## 상태·동시성
- `MCPToolContext._instance` 는 클래스 속성 싱글턴이다(`tools.py:361`, `403-413`). `AutoTrader` 는 주문 때마다 새 컨텍스트로 덮어쓴다(`auto_trader.py:565`) — 같은 프로세스에서 MCP 서버 컨텍스트와 공존하면 서로 덮는다. 락 없음.
- `MCPToolContext._start_time` 은 클래스 정의(모듈 임포트) 시점 값이다(`tools.py:362`). `uptime_seconds` 독스트링("since context creation", `tools.py:471`)과 다르다.
- `_KILL_SWITCH_PATH`·`_DART_DB_PATH` 는 외부에서 치환되는 가변 모듈 전역이다. 호출 시점에 읽으므로 치환이 반영된다(`tools.py:876`). 폴러는 "프로세스당 한 모드"를 근거로 전역 치환을 안전하다고 본다(`scripts/news_signal_poller.py:735`).
- 모든 도구는 `async` 이지만 브로커 호출(`get_quote`/`get_positions`/`get_account`/`place_order`)은 동기 HTTP 다(`src/daytrade_it/infrastructure/brokers/kiwoom_broker.py:248-364`). 호출 동안 이벤트 루프가 막힌다.
- `_tool_registry` 는 임포트 시 한 번 채워지는 전역 dict 다(`tools.py:312`).

## 에러 처리
- `execute_trade`: 모든 거부를 `ValueError` 로 던진다(`tools.py:912-1036`). 호가·포지션·DART 조회 실패는 fail-closed(`tools.py:952-956`, `977-980`, `1021-1024`). 두 번째 `get_positions()`(`tools.py:1006`)와 `get_account()`(`tools.py:1005`)는 감싸지 않아 브로커 예외가 그대로 나간다. `UUID(signal_id)` 형식 오류도 `ValueError`. `place_order` 의 `OrderRejectedError` 는 그대로 전파. 재시도·타임아웃 없음.
- `close_position`·`get_portfolio`: 브로커 예외를 그대로 전파.
- `analyze_ticker`·`get_signals`·`get_trade_history`·`list_models`: `except Exception: pass` 로 모든 예외를 삼키고 빈/부분 결과를 낸다(`tools.py:526`, `546`, `581`, `596`, `618`, `764`, `1247`, `1600`).
- `get_news`·`get_price_history`: 항상 `NotImplementedError`.
- `backtest`: 티커 없으면 `ValueError`, 날짜 형식 오류는 `strptime` 의 `ValueError`, 비 simnode 는 `require_backtest_host` 의 `RuntimeError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `tools.py:9`, `tools.py:1622-1643` | `from __future__ import annotations` 때문에 `inspect.signature(obj)` 의 `param.annotation` 이 문자열(예: `"Annotated[int, 'Hours of news history to analyze']"`)이다. `hasattr(annotation, "__metadata__")` 가 항상 False 라 모든 파라미터의 `description` 이 `""` 이고, `_get_type_name` 은 문자열 자체를 돌려준다(`tools.py:1661-1671`). `mcp_server.py:389-403` 이 이를 모르는 타입으로 보고 전부 `"string"` 으로 광고한다. 클라이언트가 스키마대로 `limit="20"`, `tickers="005930"` 을 보내면 `get_signals` 의 `active_signals[:limit]` 가 TypeError → 삼켜져 `[]`(`tools.py:742`, `764`), `backtest` 는 문자열 티커를 글자 단위로 다룬다 | `inspect.signature(obj, eval_str=True)` 또는 `typing.get_type_hints(obj, include_extras=True)` 로 해석하고, `tools/list` 스키마가 int/float/list/bool 을 내는지 단위 테스트를 추가한다 |
| 2 | Medium | `tools.py:866`, `tools.py:872`, `tools.py:875-877` | 킬 스위치 경로가 cwd 상대 경로다. 데몬은 레포 루트로 `cd` 하므로(`scripts/news_signal_daemon.sh:18`) 정상 동작하지만, 다른 cwd 에서 `AutoTrader`/`execute_trade` 를 띄우면 `data/live_STOP` 이 있어도 "없음"으로 판정돼 정지가 무시된다(fail-open). DART 경로는 없으면 fail-closed 라 상대적으로 안전 | `_REPO_ROOT`(`tools.py:1268`) 기준 절대 경로로 만들거나, 시작 시 `Path.cwd()` 가 레포 루트인지 단언한다. `preopen_check.sh:91` 의 문자열 단언도 함께 고친다 |
| 3 | Medium | `tools.py:603`, `tools.py:731-734`, `tools.py:1225-1229` | 실제 `SignalRepository.find_active(page, page_size)`(`src/daytrade_it/infrastructure/persistence/repositories.py:150-154`)에는 `ticker`·`min_confidence` 인자가 없고, `TradeRepository` 에는 `find_by_filters` 가 없다(Grep 결과 테스트 목 `tests/unit/interfaces/mcp/test_tools.py:53` 에만 존재). 실 리포지토리를 주입하면 TypeError/AttributeError 가 `except Exception: pass` 에 삼켜져 `get_signals`·`analyze_ticker` 신호·`get_trade_history` 가 항상 빈 목록을 "정상"으로 돌려준다 | 리포지토리에 해당 메서드를 만들거나 도구를 실제 시그니처에 맞추고, 광범위한 `except` 를 없애 오류를 호출자에게 드러낸다 |
| 4 | Medium | `tools.py:1576` | `ctx.settings.ml.model_dir` — `MLSettings` 에는 `model_dir` 가 없고 `model_registry_path` 만 있다(`src/daytrade_it/shared/config/settings.py:656`). `from_container` 로 `Settings` 가 주입되면 `list_models` 가 `AttributeError` 로 실패한다(이 줄은 try 밖) | `ctx.settings.ml.model_registry_path` 로 바꾼다 |
| 5 | Medium | `tools.py:1067-1131` | `close_position` 은 `limit_price` 를 호가와 대조하지 않는다. `execute_trade` 의 ±3% 밴드(C-4) 근거가 그대로 적용되는 매도 경로에서, 지나치게 낮은 지정가는 매수호가에 즉시 체결돼 사실상 시장가 매도가 된다. 킬 스위치·리스크 게이트 생략은 청산이라 의도적(`tools.py:1085-1096`)이나 가격 건전성 검사는 별개다 | `execute_trade` 의 기준가·밴드 검사(`tools.py:950-963`)를 공용 함수로 빼 `close_position` 에도 적용한다 |
| 6 | Low | `tools.py:1114` | `quantity=0` 은 falsy 라 "전량 매도"로 바뀐다. 음수는 `min(-1, held)` → `Order` 가 `ValueError("quantity must be positive")` 로 거부(`src/daytrade_it/infrastructure/brokers/base.py:186-187`) | `quantity is None` 으로 판정하고 `quantity <= 0` 은 명시적으로 거부한다 |
| 7 | Low | `tools.py:750-756`, `tools.py:611-613` | `if sig.predicted_return` 등 truthiness 검사로 `Decimal("0")` 이 `None` 으로 바뀐다. "계산된 값을 그대로 전달" 규약(`tools.py:38-58`)과 어긋난다 | `is not None` 으로 바꾼다 |
| 8 | Low | `tools.py:614`, `tools.py:94`, `tools.py:757` | `TradingSignal.expires_at` 은 `None` 일 수 있는데(`src/daytrade_it/domain/entities/signal.py:78`) `Signal.expires_at` 은 필수이고 `analyze_ticker` 는 `.isoformat()` 을 바로 부른다. 만료 없는 신호 하나가 예외를 내면 루프 전체가 삼켜져 모든 신호가 사라진다 | `expires_at: datetime \| None` 으로 바꾸고 항목 단위로 예외를 처리한다 |
| 9 | Low | `tools.py:522-525`, `950`, `976`, `1005-1006`, `1047` | 동기 브로커 HTTP 호출을 `async` 함수 안에서 직접 부른다. 같은 루프의 다른 작업이 그동안 멈춘다 | `asyncio.to_thread` 로 감싸거나 도구를 동기로 둔다 |
| 10 | Low | `tools.py:976`, `tools.py:1006` | 같은 주문에서 `get_positions()` 를 두 번 부른다. 두 번째는 fail-closed 래핑이 없고 첫 결과와 다를 수 있다 | 첫 결과(`current_positions_raw`)를 재사용한다 |
| 11 | Low | `tools.py:362`, `tools.py:469-472` | `_start_time` 이 클래스 속성이라 업타임이 모듈 임포트 기준이다(독스트링은 컨텍스트 생성 기준) | `__init__` 에서 `self._start_time = time.time()` |
| 12 | Low | `tools.py:1519-1559`, `tools.py:498-631` | `train_model` 은 고정 지표를 돌려주고(`is_placeholder=True` 로 표시), `analyze_ticker` 는 KRX 에 쓸 수 없는 Tiingo(미국) 경로에 의존하며 `name`/`exchange` 를 채우지 않는다. 레거시 표면이 MCP 도구 목록에 그대로 노출된다 | 미배선 도구는 `get_news` 처럼 `NotImplementedError` 로 통일하거나 레지스트리에서 뺀다 |

## 테스트
- `tests/unit/interfaces/mcp/test_tools.py` (685줄): `get_signals` 위험보상비 전달(`:60`), `backtest` 티커 필수·지표 전달(`:108`, `:118`), `train_model` placeholder(`:207`), `execute_trade` 리스크 거부/승인·MARKET 거부·밴드·중복 진입·무보유 매도·킬 스위치·키움 주문번호·DART 하드 공시/중지 무시/데이터 없음/낡음(`:284`~`:672`), `get_news`/`get_price_history` 미배선(`:512`, `:522`), `close_position` 지정가 SELL(`:562`).
- `tests/unit/shared/test_killswitch.py:13`, `tests/unit/shared/test_runtime_host.py:7`(`backtest` 가 엔진 전에 거부), `tests/unit/application/trading/test_auto_trader.py:157/341/704`, `tests/integration/test_backtest_real_data_integration.py:172`, `tests/conftest.py:48`·`tests/unit/conftest.py:19`(전역 경로 픽스처).
- 비어 있는 시나리오: `get_mcp_tools`/`get_tool_schema` 출력(#1), 실 `SignalRepository`/`TradeRepository` 와의 계약(#3), `list_models` 에 `Settings` 주입(#4), `close_position` 의 가격 밴드 부재·`quantity=0`(#5, #6), cwd 가 레포 루트가 아닐 때 킬 스위치(#2), `analyze_ticker`·`get_portfolio`·`get_system_status` 전반.

## 관련
- [`mcp_server.py`](mcp_server.py.md) — stdio JSON-RPC 서버, `tools/list`·`tools/call`
- [`__init__.py`](__init__.py.md) — 패키지 재수출
- `../../../../../../src/daytrade_it/application/trading/auto_trader.py` — `execute_trade` 의 실매매 호출자
- `../../../../../../src/daytrade_it/shared/killswitch.py`, `../../../../../../src/daytrade_it/domain/services/risk_manager.py`, `../../../../../../src/daytrade_it/infrastructure/external/dart_disclosure_db.py`
- `../../../../../../docs/mcp/README.md` — MCP 도구 안내(모듈 경로가 `gpt_quant_v2` 로 낡음, `docs/mcp/README.md:444`)
