# `src/daytrade_it/application/handlers/backtest.py`

> 기준 커밋 `a5f240c` · 470줄 · 계층: application · 실매매 경로: 아니오 (MCP `backtest` 도구·연구 스모크 경로)

## 역할
일봉 백테스트 핸들러다. `QuantAirflowDBClient.get_adjusted_daily_bars`(`daily_bars_adjusted`)로 종목별 일봉을 읽고(`backtest.py:194-204`), 각 봉을 15:30 KST 에 닫힌 core `Bar` 로 바꿔 krx-quant-core `run_replay` 에 넣는다(`backtest.py:268-291`). 매매 결정은 데모 규칙 `_generate_signal`(거래량 1.5배 진입, +5%/−2% 청산, `backtest.py:311-346`)이 한다. 지표 계산은 core `performance_metrics` 에 위임한다(`backtest.py:362-371`). 이 패키지에서 유일하게 import 되고 쓰이는 핸들러이며, gpt-quant-v2 원본을 Task 13·core 이전(2026-09-16)에서 고쳐 썼다(이력 6커밋). 전략이 데모라 결과는 연구 결론에 쓰이지 않는다(`scripts/research/backtest_smoke.py:92` `strategy_is_placeholder=True`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `BacktestCommand` | dataclass | `tickers, start_date, end_date, initial_capital=Decimal("100000"), strategy="news_momentum", params={}, correlation_id=None` | (`backtest.py:67-77`) |
| `BacktestTrade` | dataclass | `ticker, direction, entry_date, entry_price, exit_date, exit_price, quantity, pnl, pnl_pct` | (`backtest.py:80-92`) |
| `BacktestMetrics` | dataclass | 17개 지표 필드 | core `performance_metrics` 결과를 같은 이름으로 복사 (`backtest.py:95-115`) |
| `BacktestResult` | dataclass | `start_date, end_date, initial_capital, final_capital, metrics, trades, equity_curve` | (`backtest.py:118-128`) |
| `BacktestHandler` | 클래스 | `__init__(market_data_client, cost_model=None, market=Exchange.KOSPI)` | (`backtest.py:131-168`) |
| `BacktestHandler.handle` | async 메서드 | `(command: BacktestCommand) -> BacktestResult` | 로드 → 리플레이 → 지표 (`backtest.py:170-241`) |
| `_SignalStrategy` | 내부 클래스 | `on_event(ev, ctx)`, `close_out(book)`, `equity_curve` | core 리플레이 `Strategy` 어댑터 (`backtest.py:374-470`) |

## 데이터 흐름
- **입력**: `interfaces/mcp/tools.py:1386`(MCP `backtest` 도구, `tools.py:1311`; 진입 전 `require_backtest_host()` `tools.py:1360`), `scripts/research/backtest_smoke.py:68`·`:105`, 테스트 2곳. 명령의 `start_date`·`end_date` 는 `datetime` 이고 `.date()` 만 쓴다(`backtest.py:198-199`). 금액은 KRW.
- **처리**:
  1. 종목마다 `asyncio.to_thread(get_adjusted_daily_bars, Ticker, start, end)` (`backtest.py:194-200`), `close is None` 행 제거(`backtest.py:203`).
  2. `_simulate`: 봉을 `Bar(ts=date 15:30 KST, …)` 로 변환, OHLC 결측은 종가로 채움(`backtest.py:268-280`), `(ts, code)` 정렬(`backtest.py:281`).
  3. `run_replay(runner, bars, guard_config=_REPLAY_GUARD, market_of=…, cost_model=…, liquidate_at_end=True)` 를 스레드에서 실행(`backtest.py:283-291`).
  4. `_SignalStrategy.on_event`: 같은 종목 미체결 주문 취소(`backtest.py:399-402`) → 현재 보유로 `_generate_signal` 호출(`backtest.py:404-419`) → BUY 는 현금 10% 를 종가 `int` 지정가로, SELL 은 전량 종가 지정가로 주문(`backtest.py:425-432`) → 일자별 자산 기록(`backtest.py:455-470`).
  5. 기간 끝 `END` 청산이 있으면 `close_out` 으로 마지막 자산 점을 장부 기준으로 다시 씀(`backtest.py:292-293`, `436-453`).
  6. core `replay.trades` 를 `BacktestTrade` 로 변환(`backtest.py:295-308`), `_calculate_metrics`(`backtest.py:348-371`).
- **출력/부작용**: `BacktestResult` 반환. DB 읽기(`daily_bars_adjusted`), structlog 로그. 파일·DB 쓰기 없음(실행 기록은 호출자 `tools.py` 의 `_backtest_run_record` 가 한다).
- **외부 의존**: `krx_quant_core`(`backtest.ledger`, `backtest.replay`, `execution.*`, `market.session.KST`), `pandas`, `structlog`, `domain/services/cost_model.KoreanCostModel`(core 재수출), `QuantAirflowDBClient`(환경 변수는 클라이언트 쪽).

## 상태·동시성
`BacktestHandler` 는 무상태(의존성만 보관)라 재사용 가능하다. `_SignalStrategy` 는 실행 1회용 가변 상태(`_peak`, `_by_date`)를 가진다. DB 조회와 `run_replay` 는 `asyncio.to_thread` 로 이벤트 루프 밖에서 돈다. 종목 조회는 순차다(`backtest.py:194`).

## 에러 처리
명시적 처리 없음. DB·core 예외는 그대로 전파한다. `_SignalStrategy.on_event` 는 `assert isinstance(ev, Bar)`(`backtest.py:397`)로 이벤트 종류를 가정한다(`python -O` 에서 제거됨). 빈 봉 목록이면 `equity_curve` 가 비고 `final_capital = initial_capital`(`backtest.py:223`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `backtest.py:195-203`, `backtest.py:268-276` | 일봉을 `get_adjusted_daily_bars`(`daily_bars_adjusted`)에서 직접 읽는다. 2026-09-14 부터 이 테이블의 고가·저가·종가·거래량에 애프터마켓(16:00~20:00) 체결이 섞였다(`quant_airflow_db_client.py:98-106` docstring, CLAUDE.md "데이터 함정"). 이 핸들러는 그 종가로 지정가를 정하고(`backtest.py:425`), 다음 봉 종가 관통으로 체결을 판정하며, 자산을 평가하고, 거래량으로 진입한다(`backtest.py:327-332`). `scripts/research/backtest_smoke.py:59-66` 은 최근 20거래일만 돌리므로 전 구간이 오염 기간이다. 연구 가드 `tests/unit/scripts/test_research_price_gate.py:21` 는 `scripts/eval`·`scripts/research` 만 검사해 `src/` 의 이 경로를 잡지 못한다. | `scripts/eval/krx_session.py` 의 `regular_daily` 와 같은 정규장 일봉(분봉 09:00≤ts<15:33 집계) 소스로 바꾸거나, 2026-09-14 이후 구간 요청을 거부한다. 가드 범위를 `src/daytrade_it/application/handlers` 까지 넓힌다. |
| 2 | Medium | `backtest.py:420-433` | BUY 수량을 `cash * 0.1 / price` 로 정할 때 `cash` 는 초기자본 + 실현손익 − 보유 원가다(`backtest.py:420-424`). 같은 날 다른 종목에 걸린 미체결 매수 주문 금액을 빼지 않으므로, 종목이 10개를 넘고 같은 날 여러 신호가 나면 미체결 주문 합이 현금을 넘을 수 있다(레버리지). | 미체결 매수 금액(`oms.broker.open_orders()` 의 BUY)을 현금에서 뺀다. |
| 3 | Low | `backtest.py:298` | 모든 거래의 `direction` 을 `"SELL"` 로 적는다. 전략은 롱 진입 후 매도로 닫는 왕복만 하므로 거래 방향은 롱(BUY)이다. 소비자가 방향을 읽으면 공매도로 오해한다. | `"LONG"` 또는 `"BUY"` 로 바꾸거나 필드 의미를 docstring 에 적는다. |
| 4 | Low | `backtest.py:304-305` | `pnl` 은 core `PositionBook` 의 비용 차감 순손익인데(`krx_quant_core/execution/book.py:130`), `pnl_pct` 는 `exit/entry − 1` 총수익률이다. 같은 거래의 두 필드 기준이 다르다. | `pnl_pct = pnl / (entry_price × qty)` 로 맞추거나 이름을 `gross_return_pct` 로 바꾼다. |
| 5 | Low | `backtest.py:425` | 지정가를 `int(ev.close)` 로 자른다. 수정주가는 소수이고 호가 단위에 맞지 않을 수 있다. core 가드가 호가 단위를 검사하는지는 (미확인). | `tick_size` 로 호가 단위에 맞춘다(BUY 는 내림, SELL 은 올림 등 의도를 명시). |
| 6 | Low | `backtest.py:74` | `initial_capital` 기본값 `Decimal("100000")` 은 gpt-quant-v2 의 USD 10만 기본값이 남은 것이다. KRW 10만원이면 BUY 1회 예산이 1만원이라 대부분 종목에서 `qty == 0` 이 되어 거래가 없다(`backtest.py:428-429`). | KRW 기준 기본값으로 바꾸거나 필수 인자로 만든다. |
| 7 | Low | `backtest.py:455-470` | 자산 점을 날짜별로 덮어쓰며, 같은 날 여러 종목 봉이 순서대로 올 때마다 `_peak` 를 갱신한다(`backtest.py:462`). 그날 아직 오지 않은 종목은 전일 종가로 평가된 중간 값이 고점으로 잡힐 수 있어 낙폭이 실제보다 커질 수 있다. 또 KST 날짜를 `tzinfo=UTC` 자정으로 찍는다(`backtest.py:464`). | 그날 마지막 봉에서만 고점·낙폭을 갱신한다. 날짜 키는 KST 로 찍는다. |
| 8 | Low | `backtest.py:397` | 이벤트 종류 확인을 `assert` 로 한다. | `if not isinstance(...): return`. |

## 테스트
- `tests/unit/application/handlers/test_backtest_handler.py`: 다음 종가 관통 체결(`:65`), 미관통 미체결(`:95`), 기간 끝 청산 비용(`:110`), 비용 모델 사용(`:133`), 최종 자본에 청산 비용 포함(`:157`).
- `tests/unit/scripts/research/test_backtest_smoke.py`: 스모크 경로(`:64`).
- `tests/integration/test_backtest_real_data_integration.py`: 실데이터·MCP 경로(`:109`, `:165`).
- 비어 있는 시나리오: 2026-09-14 이후 오염 일봉 거부/정규장 대체, 같은 날 다종목 동시 매수의 현금 초과, `direction`·`pnl_pct` 의미, 빈 봉 목록.

## 관련
- `src/daytrade_it/interfaces/mcp/tools.py` (`backtest`, `_default_backtest_handler`)
- `scripts/research/backtest_smoke.py`
- `src/daytrade_it/infrastructure/external/quant_airflow_db_client.py` (`AdjustedDailyBar`)
- `scripts/eval/krx_session.py`, `tests/unit/scripts/test_research_price_gate.py`
- [`__init__.py`](__init__.py.md)
