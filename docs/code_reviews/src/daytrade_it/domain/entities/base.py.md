# `src/daytrade_it/domain/entities/base.py`

> 기준 커밋 `a5f240c` · 50줄 · 계층: domain · 실매매 경로: 예

## 역할
모든 도메인 엔티티(`NewsArticle`, `TradingSignal`, `Position`, `Trade`, `Stock`)의 pydantic 기반 클래스다(`base.py:10-50`).
UUID `id`, aware UTC `created_at`/`updated_at`, 낙관적 잠금용 `version` 을 주고, 동일성을 `id` 로 정의한다.
실매매 경로의 `TradingSignal`(`application/signals/news_entry.py`, `entry_filter.py:162-175`)과 `NewsArticle`(`scripts/news_signal_poller.py:83`)이 이 클래스를 상속하므로 데몬이 매 판정마다 실행한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Entity` | pydantic BaseModel | `id: UUID, created_at, updated_at, version>=1` | `frozen=False, validate_assignment=True, from_attributes=True`(`:20-24`) |
| `Entity.__eq__` / `__hash__` | 메서드 | id 기반 | `:31-39` |
| `Entity.bump_version` | 메서드 | `() -> Self` | version +1, `updated_at` 갱신(`:41-45`) |
| `Entity.touch` | 메서드 | `() -> Self` | `updated_at` 만 갱신(`:47-50`) |

## 데이터 흐름
- **입력**: 하위 엔티티 생성자. ORM 변환(`infrastructure/persistence/models.py:92,296`)이 `id`·`created_at`·`version` 을 그대로 넘긴다.
- **처리**: 기본값 생성(`uuid4`, `datetime.now(UTC)`, `:26-29`), 할당 시 재검증(`validate_assignment`).
- **출력/부작용**: 없음(순수 모델). 시각은 호출 시점의 벽시계다(리플레이는 `time_machine` 으로 고정, `application/replay/day_replay.py:226`).
- **외부 의존**: `pydantic` v2.

## 상태·동시성
가변 모델이다. `bump_version` 은 단순 증가라 원자적이지 않다. 낙관적 잠금 비교는 이 클래스가 아니라 저장소 쪽 책임이다(미확인: `persistence/repositories.py` 가 version 비교를 하는지).

## 에러 처리
`version < 1` 은 `ValidationError`(`:29`). 그 밖에 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:31-35` | 서로 다른 하위 클래스라도 `id` 가 같으면 같다고 판정한다(`isinstance(other, Entity)`). UUID 충돌 확률은 낮아 실영향은 거의 없다. | `type(self) is type(other)` 조건을 추가한다. |
| 2 | Low | `:20-24` | `validate_assignment=True` 와 하위 클래스의 `model_validator(mode="after")` 조합 때문에 필드 하나를 바꿀 때마다 모델 전체 검증이 다시 돈다. 중간 상태(예: `Position.quantity` 가 일시적으로 0)를 거치는 메서드가 실패한다 — `position.py` 문서 #1. `model_copy(update=…)` 는 반대로 검증을 전혀 하지 않는다(`application/signals/news_entry.py:87-104` 가 `expires_at` 을 이렇게 바꾼다). | 상태 전이 메서드는 검증된 새 인스턴스를 만들거나, `model_copy` 뒤 `model_validate` 를 부른다. |

## 테스트
`tests/unit/domain/test_entities.py` 가 하위 엔티티를 통해 간접 검증한다(`test_stock_equality_by_id`, `test_different_stocks_not_equal`). `bump_version`·`touch` 직접 테스트는 없다.

## 관련
- [news.py](news.py.md), [signal.py](signal.py.md), [position.py](position.py.md), [trade.py](trade.py.md), [stock.py](stock.py.md)
- [../../../../../../docs/adr/001-clean-architecture.md](../../../../../../docs/adr/001-clean-architecture.md)
