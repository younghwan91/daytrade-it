# `src/daytrade_it/domain/entities/signal.py`

> 기준 커밋 `a5f240c` · 103줄 · 계층: domain · 실매매 경로: 예

## 역할
매매 신호 엔티티와 방향·출처 enum 이다(`signal.py:15-103`). 라이브 진입 흐름은 NEWS 신호(`domain/services/signal_generator.py:135-153`)와
TECHNICAL 추격 금지 신호(`application/signals/entry_filter.py:162-175`)를 `combine_signals` 로 합친 COMPOSITE 신호를 만들고
(`application/signals/news_entry.py:84`), 그 신호가 `AutoTrader`(`application/trading/auto_trader.py`)와 `interfaces/mcp/tools.py` 의 `execute_trade` 를 거쳐 주문이 된다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SignalDirection` | StrEnum | `BUY`, `SELL` | `:15-19` |
| `SignalSource` | StrEnum | `NEWS`, `TECHNICAL`, `ML`, `FUNDAMENTAL`, `COMPOSITE` | `:22-29` |
| `TradingSignal` | Entity | `ticker, direction, confidence: Confidence, source, predicted_return, predicted_drawdown(<=0), risk_reward_ratio(>0), expires_at, metadata, news_article_id` | `:32-56` |
| `validate_expiration` | model_validator | `expires_at > created_at` | `:58-63` |
| `is_expired` / `is_bullish` / `is_bearish` / `is_high_confidence` | property | `-> bool` | `:75-95` |
| `has_risk_metrics` | 메서드 | `() -> bool` | 세 예측 필드가 모두 있으면 True(`:97-103`) |

## 데이터 흐름
- **입력**: `signal_generator.py:135,207,317`, `entry_filter.py:162`, ORM(`infrastructure/persistence/models.py:169`), API(`interfaces/api/routers/signals.py:191`).
- **처리**: 필드 검증 → 만료 검증. 리플레이는 `time_machine` 으로 `created_at` 을 그날 시각에 맞춘다(`application/replay/day_replay.py:226`).
- **출력/부작용**: 없음. 신호 큐(`infrastructure/messaging/signal_queue.py`)·저장소에 실린다.
- **외부 의존**: `pydantic`, `value_objects.Confidence`·`Ticker`.

## 상태·동시성
가변 엔티티. `news_entry.py:87-104` 는 `model_copy(update=…)` 로 `expires_at`·`metadata` 를 바꾸는데, `model_copy` 는 검증을 하지 않아 `validate_expiration` 이 다시 돌지 않는다.

## 에러 처리
`expires_at <= created_at` 이면 `ValueError` → `ValidationError`(`:61-62`). `predicted_drawdown > 0`, `risk_reward_ratio <= 0` 은 필드 제약 위반.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:61`, `:80` | `expires_at` 이 naive 면 aware `created_at`/`datetime.now(UTC)` 와 비교하다 `TypeError` 가 난다. pydantic 은 `TypeError` 를 `ValidationError` 로 바꾸지 않아 호출자가 잡는 예외 종류가 달라진다. 현재 라이브·리플레이는 KST aware 를 넘긴다(`day_replay.py:214`). | `expires_at: AwareDatetime | None` 로 바꾼다. |
| 2 | Low | `:52-53` | `risk_reward_ratio` 가 `gt=0` 이라 `Decimal("0")` 을 거부한다. `signal_generator.py:131-133` 은 `predicted_drawdown == 0` 일 때 `Decimal("0")` 을 넣으므로 그 경로에서 `ValidationError` 가 난다. 라이브는 `score > SIGNAL_THRESHOLD(0.15)` 만 BULLISH 라(`infrastructure/external/anthropic_client.py:95,146-147`) 도달하지 않는다. | 생성 쪽에서 0 대신 `None` 을 넣는다(signal_generator 문서 #3). |
| 3 | Low | `:22-29` vs `domain/events/trading_events.py:59` | 이벤트 `SignalGenerated.source` 의 허용값(`COMBINED`)과 이 enum(`COMPOSITE`, `FUNDAMENTAL`)이 다르다. 라이브 신호는 전부 COMPOSITE 라 이벤트로 바꿀 수 없다. | 이벤트 쪽 Literal 을 이 enum 에 맞춘다(trading_events 문서 #2). |

## 테스트
`tests/unit/domain/test_entities.py:96-130`(생성, 만료). 간접: `tests/unit/application/signals/test_entry_filter.py`, `test_news_entry.py`, `tests/unit/domain/test_signal_generator.py`.
비어 있는 시나리오: naive `expires_at`, `risk_reward_ratio=0`, `model_copy` 후 만료 위반.

## 관련
- [base.py](base.py.md), [../services/signal_generator.py](../services/signal_generator.py.md), [../services/risk_manager.py](../services/risk_manager.py.md)
- [../../../../../../src/daytrade_it/application/signals/entry_filter.py](../../../../../../src/daytrade_it/application/signals/entry_filter.py)
