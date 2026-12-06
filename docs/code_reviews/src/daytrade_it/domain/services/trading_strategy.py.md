# `src/daytrade_it/domain/services/trading_strategy.py`

> 기준 커밋 `a5f240c` · 151줄 · 계층: domain · 실매매 경로: 아니오

## 역할
포지션 크기 산정과 고정 익절/손절 판정 헬퍼다(`trading_strategy.py:38-151`). 감성 단독 신호 생성 메서드(`evaluate_signal`)는 제거됐다(`:3-28`).
`src`·`scripts` 에서 `NewsBasedStrategy`·`StrategyConfig` 를 쓰는 곳은 `domain/services/__init__.py:20` 재수출뿐이다(검색 0건). 라이브 청산은
`application/trading/auto_trader.py` 의 `TradingLimits`(15:00 청산, VWAP 조기 청산 등)가 담당하고, 진입 수량은 1주 고정이다(`interfaces/mcp/tools.py:841-844`). 미사용 gpt-quant-v2 잔재다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `StrategyConfig` | frozen dataclass | `take_profit_pct=5.0, stop_loss_pct=2.0, max_position_pct=5.0` | `:38-50` |
| `NewsBasedStrategy.calculate_position_size` | 메서드 | `(signal, account_value) -> int` | 계좌 × 5% × 확신도 ÷ 가격(`:71-108`) |
| `NewsBasedStrategy.should_exit` | 메서드 | `(position, current_price: Price) -> (bool, str)` | 고정 익절·손절(`:110-145`) |

## 데이터 흐름
- **입력**: 호출자 없음(테스트만).
- **처리**: `calculate_position_size`: `metadata["current_price"]` 가 있으면 그 가격으로 나누고(`:101-105`), 없으면 100 으로 나눈다(`:108`).
  `should_exit`: 평단 대비 수익률을 계산해 숏이면 부호 반전(`:130-135`) → 익절(`:138`)·손절(`:142`) 비교.
- **출력/부작용**: 정수 수량, `(bool, reason)`. 부작용 없음.
- **외부 의존**: `entities.Position`·`TradingSignal`, `value_objects.Price`.

## 상태·동시성
무상태.

## 에러 처리
`metadata["current_price"]` 가 숫자 문자열이 아니면 `decimal.InvalidOperation` 이 전파된다(`:102`). 그 밖에 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:107-108` | 가격이 없으면 "$100/share" 가정으로 수량을 낸다(미국 시스템 잔재). KRW 계좌에서는 수천 배 어긋난 수량이다. | 가격이 없으면 0 또는 예외를 돌려준다. |
| 2 | Low | `:48-49`, `:137-143` | 고정 5% 익절·2% 손절은 레포 방침(학습된 맥락 의존 청산, 승자를 일찍 자르지 않음)과 어긋나며 평가된 근거가 없다. 미사용이라 실영향은 없다. | 제거하거나 미사용으로 명시한다. |
| 3 | Low | `:113`, `value_objects/price.py:19` | `Price` 의 기본 통화는 USD 이고 소수 둘째 자리까지 허용한다. KRW 가격을 이 타입으로 넘기는 경로가 없다. | `Decimal` 을 직접 받는다. |
| 4 | Low | 파일 전체 | 런타임 호출자 0건인데 `domain/services/__init__.py:20` 이 라이브 import 경로에 이 모듈을 끌어들인다. | 정리 대상. |

## 테스트
`tests/unit/domain/test_trading_strategy.py`(7건: `evaluate_signal` 제거 확인, 크기 산정, 익절·손절).

## 관련
- [signal_generator.py](signal_generator.py.md), [__init__.py](__init__.py.md), [../value_objects/price.py](../value_objects/price.py.md)
- [../../../../../../src/daytrade_it/application/trading/auto_trader.py](../../../../../../src/daytrade_it/application/trading/auto_trader.py)
