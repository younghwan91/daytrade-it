# `src/daytrade_it/domain/value_objects/confidence.py`

> 기준 커밋 `a5f240c` · 89줄 · 계층: domain · 실매매 경로: 예

## 역할
0.0~1.0 확신도 값 객체다(`confidence.py:10-89`). 라이브 신호의 `TradingSignal.confidence` 타입이며(`entities/signal.py:49`),
`signal_generator.py:138,210,320` 과 `application/signals/entry_filter.py:165` 가 생성한다. ORM(`infrastructure/persistence/models.py:169`)과 API(`interfaces/api/routers/signals.py:191`)도 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Confidence` | ValueObject | `value: float ∈ [0,1]` | `:10-25` |
| `is_high` / `is_low` / `is_medium` | property | `>0.7` / `<0.3` / `0.3..0.7` | `:27-40` |
| `as_percentage` | property | `value×100` | `:42-45` |
| 비교 연산자 | 메서드 | `Confidence` 끼리, `__eq__` 는 float 도 | `:55-85` |

## 데이터 흐름
- **입력**: 위 생성처의 float.
- **처리**: 범위 검사(`:23-24`).
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`.

## 상태·동시성
불변.

## 에러 처리
범위 밖(NaN 포함, 비교가 거짓이므로)은 `ValueError` → `ValidationError`(`:23-24`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:27-30` vs `entities/signal.py:92-95` | "높음" 기준이 두 곳에서 다르다: 여기는 `> 0.7`, `TradingSignal.is_high_confidence` 는 `>= 0.7`. 0.7 인 신호가 한쪽에서만 높음이다. | 한 곳(`Confidence.is_high`)으로 통일한다. |
| 2 | Low | `:55-61` | `__eq__` 가 `float` 만 받고 `int` 는 `NotImplemented` 라 `Confidence(value=1.0) == 1` 이 False 다. `Percentage`(`percentage.py:58`)는 int 도 받는다. | `(int, float)` 로 맞춘다. |

## 테스트
`tests/unit/domain/test_value_objects.py:131-148`(`TestConfidence`: 범위, 구간 property, 비교).

## 관련
- [base.py](base.py.md), [../entities/signal.py](../entities/signal.py.md), [../services/signal_generator.py](../services/signal_generator.py.md)
