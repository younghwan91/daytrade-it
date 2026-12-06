# `src/daytrade_it/domain/value_objects/base.py`

> 기준 커밋 `a5f240c` · 35줄 · 계층: domain · 실매매 경로: 예

## 역할
값 객체(`Ticker`, `Confidence`, `Sentiment`, `Price`, `Percentage`, `Volume`)의 불변 pydantic 기반 클래스다(`base.py:8-35`).
값 동등성·해시·repr 기본 구현을 준다. 라이브 경로의 `Ticker`·`Confidence`·`Sentiment` 가 이 클래스를 상속한다(각 문서 참고).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ValueObject` | pydantic BaseModel | `frozen=True, extra="forbid", validate_assignment=True, arbitrary_types_allowed=True` | `:15-20` |
| `__hash__` | 메서드 | `hash(tuple(sorted(model_dump().items())))` | `:22-24` |
| `__eq__` | 메서드 | 같은 클래스이고 `model_dump()` 가 같으면 True | `:26-30` |
| `__repr__` | 메서드 | `ClassName(k=v, …)` | `:32-35` |

## 데이터 흐름
- **입력**: 하위 클래스 생성자.
- **처리**: pydantic 검증. 하위 클래스 대부분이 `__hash__`·`__eq__`·`__repr__` 를 다시 정의한다(`ticker.py:39-53`, `confidence.py:51-61`, `sentiment.py:125-141` 등).
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic` v2.

## 상태·동시성
불변(`frozen=True`). 동시성 문제 없음.

## 에러 처리
`extra="forbid"` 로 알 수 없는 필드는 `ValidationError`. 재할당은 `ValidationError`(frozen).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:22-24` | 필드 값이 dict·list 같은 비해시 타입이면 `hash` 가 `TypeError` 를 낸다. 현재 하위 클래스는 스칼라 필드만 있어 문제없다. | 하위 클래스가 필드 튜플로 해시하도록 둔다(현행처럼). |
| 2 | Low | `:17`, `:18` | `frozen=True` 인데 `validate_assignment=True` 는 할당이 금지돼 의미가 없다. `arbitrary_types_allowed` 도 쓰는 하위 클래스가 없다. | 두 설정을 지워 의도를 분명히 한다. |

## 테스트
`tests/unit/domain/test_value_objects.py` 가 하위 클래스를 통해 간접 검증한다. 기반 클래스 직접 테스트는 없다.

## 관련
- [ticker.py](ticker.py.md), [confidence.py](confidence.py.md), [sentiment.py](sentiment.py.md), [price.py](price.py.md), [percentage.py](percentage.py.md), [volume.py](volume.py.md)
