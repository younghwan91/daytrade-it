# `src/daytrade_it/domain/events/base.py`

> 기준 커밋 `a5f240c` · 65줄 · 계층: domain · 실매매 경로: 아니오

## 역할
도메인 이벤트의 불변 pydantic 기반 클래스다(`base.py:15-65`). 이벤트 ID·종류(클래스명 자동)·발생 시각(aware UTC)·상관/원인 ID·메타데이터를 가진다.
소비자는 Redis 발행기 `infrastructure/messaging/event_publisher.py:16,66,78,109,157` 와 `trading_events.py` 의 하위 클래스다.
이벤트를 만드는 핸들러 세 개(`news_analysis.py:19`, `signal_generation.py:23`, `trade_execution.py:20`)는 존재하지 않는 `*Event` 이름을 import 해 깨져 있고,
`EventPublisher` 를 생성하는 코드도 `src`·`scripts` 에 없다(docstring 예시 `event_publisher.py:36` 뿐). 따라서 런타임에 이벤트가 발행되지 않는다(ADR 003 의 이벤트 구동 설계 잔재).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DomainEvent` | pydantic BaseModel(frozen, extra=forbid) | `event_id, event_type, occurred_at, correlation_id, causation_id, metadata` | `:31-41` |
| `__init__` | 생성자 | `(**data)` | `event_type` 비면 클래스명으로 채움(`:43-46`) |
| `with_correlation` / `with_causation` | 메서드 | `(UUID) -> DomainEvent` | `model_copy(update=…)`(`:48-54`) |
| `to_dict` | 메서드 | `() -> dict` | JSON 직렬화(`:56-65`) |

## 데이터 흐름
- **입력**: 하위 이벤트 생성자.
- **처리**: 생성 시 `event_type` 자동 설정 → pydantic 검증.
- **출력/부작용**: 없음(`to_dict` 는 dict 반환).
- **외부 의존**: `pydantic`.

## 상태·동시성
`frozen=True` 로 필드 재할당은 막히지만 `metadata` dict 내부는 바꿀 수 있다(`:36`).

## 에러 처리
`extra="forbid"` 로 알 수 없는 필드는 `ValidationError`. 그 밖에 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:36`, `:39` | "불변" 이벤트지만 `metadata` 는 가변 dict 다. 발행 후 수정하면 이미 직렬화된 사본과 달라진다. | `Mapping` + 생성 시 복사, 또는 `frozendict` 류로 바꾼다. |
| 2 | Low | `:48-54` | `model_copy(update=…)` 는 검증을 건너뛰어 잘못된 타입의 ID 도 들어간다. | `model_validate({**self.model_dump(), ...})` 로 만든다. |
| 3 | Low | `:56-65` | `model_dump(mode="json")` 이 이미 UUID·datetime 을 문자열로 바꾸므로 `:58-64` 의 재설정은 중복이다. | 제거한다. |

## 테스트
`tests/unit/domain/test_events.py:20-52`(`TestDomainEvent`: ID, 시각, 종류 자동 설정, 불변성, `to_dict`, 상관 ID).

## 관련
- [trading_events.py](trading_events.py.md)
- [../../../../../../docs/adr/003-event-driven.md](../../../../../../docs/adr/003-event-driven.md)
- [../../../../../../src/daytrade_it/infrastructure/messaging/event_publisher.py](../../../../../../src/daytrade_it/infrastructure/messaging/event_publisher.py)
