# `src/daytrade_it/domain/entities/trade.py`

> 기준 커밋 `a5f240c` · 146줄 · 계층: domain · 실매매 경로: 아니오

## 역할
주문·체결·청산 생애를 표현하는 거래 엔티티와 상태 enum 이다(`trade.py:15-146`).
생성처는 `application/handlers/trade_execution.py:181,281` 과 ORM(`infrastructure/persistence/models.py:232`)이다. `trade_execution.py:20-21` 은
존재하지 않는 `TradeExecutedEvent`·`Money`·`Quantity` 를 import 해 import 단계에서 깨진다(`handlers/__init__.py:20-37`). 라이브 데몬은 이 엔티티 대신
`AutoTrader` 의 JSONL 장부를 쓴다(`application/trading/auto_trader.py` `_record`). `TradeStatus` 는 API 라우터(`interfaces/api/routers/trades.py`)가 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TradeStatus` | StrEnum | `PENDING, FILLED, PARTIALLY_FILLED, CANCELLED, REJECTED, EXPIRED` | `:15-23` |
| `Trade` | Entity | `signal_id, ticker, direction: SignalDirection, quantity(>0), entry_price, exit_price, status, pnl, fees(>=0), filled_at, closed_at` | `:41-51` |
| `validate_trade_state` | model_validator | 상태 일관성 | `:53-62` |
| `is_open` / `is_closed` / `is_pending` / `is_cancelled` / `notional_value` / `return_pct` | property | — | `:74-109` |
| `fill` | 메서드 | `(price, filled_at=None)` | `:111-118` |
| `close` | 메서드 | `(exit_price, fees=0, closed_at=None)` | 손익 계산(`:120-139`) |
| `cancel` | 메서드 | `()` | PENDING 만(`:141-146`) |

## 데이터 흐름
- **입력**: 위 생성처. 가격은 `Decimal` KRW.
- **처리**: `fill` → `close`(`direction == SELL` 이면 부호 반전, `:134-136`) → `pnl = 가격차 × 수량 − 누적 fees`(`:138`).
- **출력/부작용**: 없음. 저장은 `infrastructure/persistence/repositories.py`.
- **외부 의존**: `pydantic`, `entities.signal.SignalDirection`, `value_objects.Ticker`.

## 상태·동시성
가변 엔티티. 상태 전이 검사가 `cancel` 에만 있다.

## 에러 처리
상태 불일치는 `ValidationError`(`:56-61`). `close` 는 `entry_price` 없으면 `ValueError`(`:126-127`). `cancel` 은 PENDING 이 아니면 `ValueError`(`:143-144`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:111-118` | `fill` 이 현재 상태를 보지 않아 CANCELLED/REJECTED 거래도 FILLED 로 바뀐다. | 허용 전이(PENDING/PARTIALLY_FILLED → FILLED)만 받는다. |
| 2 | Low | `:120-139` | `close` 가 상태를 보지 않고(PENDING 이어도 `entry_price` 만 있으면 닫힘), 두 번 부르면 `fees` 가 누적돼(`:130`) 손익이 이중 차감된다. `status` 도 바꾸지 않는다. | 이미 닫힌 거래면 거부하고, 닫힘 상태를 명시한다. |
| 3 | Low | `:134-136` | `direction == SELL` 을 공매도 진입으로 해석한다. KRX 개인 계좌는 공매도를 하지 않으므로(레포 방침, `application/signals/news_entry.py:71-73`) SELL 거래는 롱 청산 주문일 가능성이 높고, 그 경우 손익 부호가 뒤집힌다(미확인: 생성처가 SELL 을 어떤 의미로 쓰는지 — 생성처가 깨져 있음). | 진입 방향과 주문 방향을 분리한 필드로 표현한다. |
| 4 | Low | `:113`, `:124` | 함수 안에서 `from datetime import UTC` 를 매번 import 한다. | 모듈 상단으로 옮긴다. |

## 테스트
`tests/unit/domain/test_entities.py:132-156`(생성, `fill`). `close` 손익(BUY/SELL), `cancel`, 상태 전이 위반 미검증.

## 관련
- [signal.py](signal.py.md), [base.py](base.py.md), [../events/trading_events.py](../events/trading_events.py.md)
- [../../../../../../src/daytrade_it/application/handlers/trade_execution.py](../../../../../../src/daytrade_it/application/handlers/trade_execution.py)
