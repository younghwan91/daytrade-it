# `src/daytrade_it/application/handlers/trade_execution.py`

> 기준 커밋 `a5f240c` · 401줄 · 계층: application · 실매매 경로: 아니오 (import 불가)

## 역할
gpt-quant-v2 의 주문 실행 핸들러다. 신호 조회·중복 확인 → 시세 → 포지션 크기 → 브로커 `submit_order` → 거래 저장·이벤트 발행 순서로 주문을 낸다(`trade_execution.py:76-87`). 수동 주문(`execute_manual`)과 포지션 청산(`close_position`)도 있다. 최상위 import 가 깨져 있어(`trade_execution.py:20` `TradeExecutedEvent` 없음 — 실제 `TradeExecuted` `domain/events/trading_events.py:75`; `:21` `Money`·`Quantity` 가 `domain/value_objects/__init__.py` 에 없음) 모듈이 import 되지 않으며 `handlers/__init__.py:108-118` 이 이를 삼킨다. 호출자가 없다. 현행 주문 경로는 `application/trading/auto_trader.py` 와 `infrastructure/brokers/*` 다. `domain/services/risk_manager.py:98-110` 은 이 핸들러에 위험 점검이 없다는 점을 기록해 두었다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ExecuteTradeCommand` | dataclass | `signal_id: UUID, quantity=None, limit_price=None, correlation_id=None` | `limit_price=None` 이면 시장가 (`trade_execution.py:34-41`) |
| `ManualTradeCommand` | dataclass | `ticker, direction, quantity, limit_price=None, correlation_id=None` | (`trade_execution.py:44-52`) |
| `PositionSizingConfig` | dataclass | 5%·$10,000·$100·1%·2% | USD 기본값 (`trade_execution.py:55-63`) |
| `TradeExecutionResult` | dataclass | `trade, success, message, order_id=None` | (`trade_execution.py:66-73`) |
| `TradeExecutionHandler` | 클래스 | `__init__(signal_repository, trade_repository, broker, pubsub, config=None)` | (`trade_execution.py:76-102`) |
| `execute_from_signal` | async 메서드 | `(ExecuteTradeCommand) -> TradeExecutionResult` | (`trade_execution.py:104-246`) |
| `execute_manual` | async 메서드 | `(ManualTradeCommand) -> TradeExecutionResult` | (`trade_execution.py:248-322`) |
| `close_position` | async 메서드 | `(ticker, correlation_id=None) -> TradeExecutionResult` | 브로커 포지션 반대 방향 수동 주문 (`trade_execution.py:362-401`) |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `TradeExecutionHandler`·`ExecuteTradeCommand` 결과 이 파일, `handlers/__init__.py`, `risk_manager.py` docstring 뿐).
- **처리** (`execute_from_signal`): `signal_repo.get_by_id` → 만료 확인(`:124-140`) → `trade_repo.get_by_signal_id` 중복 확인(`:143-150`) → `broker.get_quote`(`:153`) → 수량(명령값 또는 `_calculate_position_size` `:324-360`) → `Trade(PENDING)` 생성(`:181-191`) → `broker.submit_order(order_type="limit" if limit_price else "market")`(`:194-201`) → 응답의 `filled` 로 상태 갱신, 체결가 `Money(currency="USD")`(`:203-212`) → `trade_repo.save`(`:226`) → `trades.{ticker}` 발행(`:229-239`).
- **출력/부작용**: 브로커 주문(실주문 가능), DB 저장, Redis 발행.
- **외부 의존**: `BaseBroker`, `SignalRepository`, `TradeRepository`, `RedisPubSub`(TYPE_CHECKING; `redis_pubsub` 모듈은 저장소에 없음).

## 상태·동시성
핸들러는 의존성·설정만 보관한다. 신호별 중복 확인과 주문 제출 사이에 락·유일성 보장이 없다(`trade_execution.py:143-201`).

## 에러 처리
`submit_order` 의 모든 예외를 잡아 `REJECTED` 로 적고 사유를 메타데이터에 남긴다(`trade_execution.py:220-223`, `310-313`). `SignalDirection(command.direction.upper())`(`:269`)의 `ValueError`, 저장·발행 예외는 전파한다. 재시도·타임아웃·체결 조회 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `trade_execution.py:20-21` | `TradeExecutedEvent`, `Money`, `Quantity` 가 존재하지 않아 import 가 실패한다. `handlers/__init__.py` 가 이를 숨겨 공개 API 처럼 보인다. | 호출자가 없으므로 파일을 지운다. 주문 경로가 두 개 있는 것처럼 보이는 혼선도 사라진다. |
| 2 | Medium | `trade_execution.py:194-201`, `290-297`, 파일 전체 | 되살리면 레포 안전 장치를 모두 우회한다: `data/live_STOP` 킬스위치·`--paper` 모드 확인이 없고, `RiskManager`/`risk_gate` 를 부르지 않으며(`risk_manager.py:98-103` 이 이를 명시), `limit_price` 가 없으면 시장가를 보낸다(레포 방침은 시장가 거부). | 지우는 것이 맞다. 남긴다면 import 시점에 `NotImplementedError` 를 던지게 막는다. |
| 3 | Low | `trade_execution.py:143-201` | 같은 신호로 두 요청이 동시에 오면 둘 다 `get_by_signal_id` 를 통과해 이중 주문이 나간다(확인-후-실행, 유일성 제약·락 없음). | 신호 ID 에 유일 제약을 두고 주문 전에 PENDING 행을 먼저 쓴다. |
| 4 | Low | `trade_execution.py:220-223` | 제출 응답 타임아웃처럼 브로커는 주문을 받았는데 예외가 난 경우도 `REJECTED` 로 적는다. 살아 있는 주문이 장부에서 사라진다. | 예외 시 `UNKNOWN` 상태로 두고 주문 조회로 대사한다. |
| 5 | Low | `trade_execution.py:59-63`, `208-211`, `340-341` | USD 가정(`$10k`·`$100`, `currency="USD"`)과 포트폴리오 조회 실패 시 10만 가정 대체가 남아 있다. 계좌 조회 실패 시 가짜 자본으로 크기를 정한다. `risk_per_trade_pct`·`default_stop_loss_pct` 는 쓰이지 않는다. | 지운다(1번). |
| 6 | Low | `trade_execution.py:163` | `if command.quantity:` 는 `Decimal("0")` 을 거짓으로 보아 명시적 0 수량이 자동 크기로 바뀐다. | `is not None` 비교. |

## 테스트
이 모듈을 import 하는 테스트가 없다(`handlers/__init__.py:26-28` NOTE 와 일치).

## 관련
- [`__init__.py`](__init__.py.md)
- `src/daytrade_it/domain/services/risk_manager.py` (`validate_trade` 의도된 호출 위치 설명)
- `src/daytrade_it/application/trading/auto_trader.py` (현행 주문 경로)
- `src/daytrade_it/infrastructure/brokers/`
