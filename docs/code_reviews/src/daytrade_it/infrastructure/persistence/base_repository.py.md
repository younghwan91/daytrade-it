# `src/daytrade_it/infrastructure/persistence/base_repository.py`

> 기준 커밋 `a5f240c` · 257줄 · 계층: infrastructure · 실매매 경로: 간접(`SignalRepository.add` 가 상속)

## 역할
엔티티·모델 타입 파라미터를 받는 제네릭 CRUD 리포지토리(`BaseRepository`)와 페이지 결과 컨테이너(`PaginationResult`)다(`base_repository.py:17-257`). `repositories.py` 의 News/Signal/Trade/Position 리포지토리가 상속한다. 데몬은 `uow.signals.add(composite)` 로 이 클래스의 `add` 를 쓴다(`scripts/news_signal_poller.py:496`). PEP 695 제네릭 문법(`class X[T]`)을 쓰므로 Python 3.12 이상이 필요하다(`:17,50`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `PaginationResult[TEntity]` | class | `(items, total, page, page_size)` | `total_pages`, `has_next`, `has_previous`(`:17-47`) |
| `BaseRepository[TEntity, TModel]` | ABC | `__init__(session: AsyncSession)` | 하위 클래스가 `_model_class`, `_to_entity`, `_from_entity` 구현(`:50-82`) |
| `get_by_id` | async | `(UUID) -> TEntity \| None` | `session.get`(`:84-96`) |
| `get_all` | async | `(page=1, page_size=50, order_by=None, order_desc=False) -> PaginationResult` | count + offset/limit(`:98-147`) |
| `add` / `add_many` | async | `(entity) -> entity` | add + flush(커밋 아님)(`:149-175`) |
| `update` | async | `(entity) -> entity` | `session.merge` + flush(`:177-189`) |
| `delete` | async | `(UUID) -> bool` | `:191-205` |
| `exists`, `count` | async | — | `:207-233` |
| `_execute_query` | async(보호) | `(query, page=None, page_size=None) -> list` | 하위 리포지토리 공용(`:235-257`) |

## 데이터 흐름
- **입력**: `AsyncSession`(UoW 가 주입, `unit_of_work.py:56-89`), 도메인 엔티티.
- **처리**: `_from_entity` → `session.add/merge` → `flush`(`:158-161,186-189`). 조회는 `select(...)` → `_to_entity`.
- **출력/부작용**: 같은 트랜잭션에 INSERT/UPDATE/DELETE 를 flush 한다. 커밋은 UoW 호출자 몫(`news_signal_poller.py:497`).
- **외부 의존**: SQLAlchemy.

## 상태·동시성
세션 참조 하나(`:66`). 세션 수명은 UoW 가 관리한다.

## 에러 처리
잡는 예외가 없다. DB 예외는 그대로 전파되고 UoW `__aexit__` 가 rollback 한다(`unit_of_work.py:103-105`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `base_repository.py:125-128` | `order_by` 문자열로 `getattr` 을 하므로 컬럼이 아닌 속성(예: `"to_entity"`)도 통과해 `.desc()` 에서 `AttributeError` 가 난다. MCP 등 외부 입력이 닿으면 500 류 오류가 된다(현재 외부 노출 여부 미확인). | `self._model_class.__table__.columns` 에 있는 이름만 허용한다. |
| 2 | Low | `base_repository.py:135,251-253` | `page < 1` 이면 음수 offset 이 되어 DB 오류가 난다. | `page >= 1`, `page_size >= 1` 을 검증한다. |
| 3 | Low | `base_repository.py:177-189` | `update` 가 merge 로 전체 덮어쓰며 `version`/`updated_at` 을 올리거나 비교하지 않는다(낙관적 잠금 없음, `models.py.md` #2). | 엔티티 쪽에서 갱신하거나 `version_id_col` 을 쓴다. |

## 테스트
직접 테스트 없음(Grep `BaseRepository|PaginationResult` in tests: 없음).
비어 있는 시나리오: 페이지 계산(`total_pages`, 경계), 잘못된 `order_by`, `update` 의 merge 동작.

## 관련
- `src/daytrade_it/infrastructure/persistence/repositories.py`, `models.py`, `unit_of_work.py`
