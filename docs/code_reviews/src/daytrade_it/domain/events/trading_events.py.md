# `src/daytrade_it/domain/events/trading_events.py`

> 기준 커밋 `a5f240c` · 170줄 · 계층: domain · 실매매 경로: 아니오

## 역할
매매 생애 이벤트 8종을 정의한다(`trading_events.py:17-170`): 뉴스 분석, 신호 생성·만료, 체결·청산, 포지션 갱신, 위험 한도 위반, 시스템 상태 변화.
gpt-quant-v2 의 이벤트 구동 설계(ADR 003) 유래다. 런타임 발행 경로가 없다 — 이벤트를 만드는 핸들러들이 `NewsAnalyzedEvent`(`application/handlers/news_analysis.py:19`),
`SignalGeneratedEvent`(`signal_generation.py:23`), `TradeExecutedEvent`(`trade_execution.py:20`)를 import 하는데 이 파일의 실제 이름은 `NewsAnalyzed`·`SignalGenerated`·`TradeExecuted` 다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `NewsAnalyzed` | DomainEvent | `article_id, ticker: str, sentiment_score[-1,1], sentiment_label, confidence[0,1], keywords, analysis_duration_ms` | `:17-36` |
| `SignalGenerated` | DomainEvent | `signal_id, ticker, direction, confidence, source: Literal["NEWS","TECHNICAL","ML","COMBINED"], predicted_return, predicted_drawdown, risk_reward_ratio, expires_at, trigger_news_id` | `:39-64` |
| `SignalExpired` | DomainEvent | `signal_id, ticker, reason` | `:67-72` |
| `TradeExecuted` | DomainEvent | `trade_id, signal_id, ticker, direction, quantity: int, price, total_value, fees, broker_order_id` | `:75-99` |
| `TradeClosed` | DomainEvent | `trade_id, ticker, exit_price, pnl, pnl_percent, hold_duration_seconds, exit_reason` | `:102-121` |
| `PositionUpdated` | DomainEvent | `position_id, ticker, quantity: int, average_price, current_price, unrealized_pnl, unrealized_pnl_percent` | `:124-143` |
| `RiskLimitBreached` | DomainEvent | `limit_type, limit_value, actual_value, action_taken, affected_tickers` | `:146-161` |
| `SystemHealthChanged` | DomainEvent | `component, previous_status, current_status, details` | `:164-170` |

## 데이터 흐름
- **입력**: 없음(위 근거로 생성 경로가 끊겨 있다). 테스트만 생성한다.
- **처리**: pydantic 검증.
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`, `events/base.py`.

## 상태·동시성
없음(불변 모델).

## 에러 처리
Literal·범위 위반 시 `ValidationError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | 파일 전체, 참조 `handlers/news_analysis.py:19`, `signal_generation.py:23`, `trade_execution.py:20` | 클래스 이름이 바뀌었는데(`*Event` 접미사 제거) 핸들러 import 가 따라오지 않아 세 핸들러가 import 단계에서 실패한다. `handlers/__init__.py:20-37` 이 `_optional_import` 로 격리해 다른 모듈은 살렸지만, 결과적으로 이 파일의 이벤트는 런타임에 한 번도 만들어지지 않는다. | 핸들러를 고치거나, 핸들러·이벤트 계층을 함께 미사용으로 정리한다. |
| 2 | Low | `:59` vs `entities/signal.py:22-29` | `SignalGenerated.source` 허용값에 `COMBINED` 가 있고 `COMPOSITE`·`FUNDAMENTAL` 이 없다. 라이브 신호는 전부 `COMPOSITE`(`domain/services/signal_generator.py:321`)라 이벤트로 바꾸면 `ValidationError` 다. | `SignalSource` enum 을 그대로 필드 타입으로 쓴다. |
| 3 | Low | `:60-62` vs `entities/signal.py:51-53` | 엔티티에서는 선택값인 `predicted_return`·`predicted_drawdown`·`risk_reward_ratio` 가 이벤트에서는 필수 float 다. TECHNICAL 단독 신호처럼 값이 없는 신호는 이벤트로 바꿀 수 없다. | `float | None` 으로 맞춘다. |
| 4 | Low | `:95`, `:139` | 수량이 `int` 인데 엔티티(`entities/trade.py:44`, `entities/position.py:25`)는 `Decimal` 이다. | 타입을 맞춘다. |
| 5 | Low | `events/__init__.py:3-17` | 패키지가 `SignalExpired`·`TradeClosed`·`RiskLimitBreached`·`SystemHealthChanged` 를 재수출하지 않는다. | `__all__` 에 추가한다. |

## 테스트
`tests/unit/domain/test_events.py:54-125`(`NewsAnalyzed`, `SignalGenerated`, `TradeExecuted`, `PositionUpdated` 생성). `SignalExpired`, `TradeClosed`, `RiskLimitBreached`, `SystemHealthChanged` 와 source Literal 불일치 미검증.

## 관련
- [base.py](base.py.md), [../entities/signal.py](../entities/signal.py.md), [../entities/trade.py](../entities/trade.py.md)
- [../../../../../../src/daytrade_it/application/handlers/__init__.py](../../../../../../src/daytrade_it/application/handlers/__init__.py)
