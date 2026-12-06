# `src/daytrade_it/infrastructure/persistence/unit_of_work.py`

> 기준 커밋 `a5f240c` · 168줄 · 계층: infrastructure · 실매매 경로: 간접(데몬의 신호 저장·중복 확인)

## 역할
세션 하나에 리포지토리 5종을 묶는 Unit of Work 다(`unit_of_work.py:20-33`). `async with` 로 세션을 열고, 명시적 `commit()` 이 없으면 닫을 때 변경이 버려진다. 크론 데몬이 (기사, 종목) 신호 중복 확인(`scripts/news_signal_poller.py:358-366`)과 신호 저장(`:495-497`)에 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `UnitOfWork` | class | `__init__(db_manager: DatabaseManager)` | `:35-47` |
| `UnitOfWork.session` | property | `-> AsyncSession` | 시작 전이면 `RuntimeError`(`:50-54`) |
| `news`, `signals`, `trades`, `positions`, `price_bars` | property | 리포지토리 지연 생성 | `:56-89` |
| `__aenter__` / `__aexit__` | async | — | 세션 생성 / 예외 시 rollback 후 close(`:91-108`) |
| `commit`, `rollback`, `refresh` | async | — | 세션 없으면 아무것도 하지 않음(`:118-144`) |
| `get_unit_of_work` | async CM | `(db_manager) -> UnitOfWork` | `async with UnitOfWork(...)` 래퍼(`:147-168`) |

## 데이터 흐름
- **입력**: `DatabaseManager`(`database.py`). 호출자 `scripts/news_signal_poller.py:358,495`.
- **처리**: `__aenter__` → `db_manager.session_factory()`(`:93`) → 리포지토리 속성 접근 시 같은 세션으로 생성(`:56-89`) → 호출자가 `commit()`(`news_signal_poller.py:497`) → `__aexit__` 에서 close·리포지토리 초기화(`:103-108`).
- **출력/부작용**: DB 트랜잭션(커밋 시 `trading_signals` INSERT 등).
- **외부 의존**: SQLAlchemy `AsyncSession`.

## 상태·동시성
가변 상태: `_session` 과 리포지토리 캐시 5개(`:42-47`). 같은 인스턴스를 중첩 `async with` 하면 `_session` 을 덮어써 바깥 세션이 닫히지 않는다(`:93`). 재진입을 지원하지 않는다. 데몬은 호출마다 새 인스턴스를 만든다.

## 에러 처리
`__aexit__` 는 예외가 있으면 rollback 한 뒤 close 한다(`:103-106`). 예외는 삼키지 않는다(반환값 None). `commit`/`rollback`/`refresh` 는 세션이 없으면 조용히 아무것도 하지 않는다(`:123-124,131-132,143-144`). 재시도는 없다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `unit_of_work.py:103-108` | `rollback()` 자체가 예외를 던지면(커넥션 끊김 등) `close()` 와 상태 초기화가 실행되지 않아 세션·커넥션이 남는다. | `try/finally` 로 close 를 보장한다. |
| 2 | Low | `unit_of_work.py:118-144` | 시작 전 `commit()` 이 예외 없이 무시된다. 호출 순서 실수가 데이터 유실로 조용히 이어질 수 있다. `session` 속성은 같은 상황에서 `RuntimeError` 를 던진다(`:52-53`). | `commit`/`rollback` 도 `self.session` 을 거쳐 같은 예외를 내게 한다. |

## 테스트
직접 테스트 없음. `tests/unit/scripts/test_news_signal_poller.py:176,302` 가 `UnitOfWork` 를 대체 객체로 바꾼다.
비어 있는 시나리오: 예외 시 rollback, commit 없이 종료 시 미반영, 중첩 사용.

## 관련
- `src/daytrade_it/infrastructure/persistence/database.py`, `repositories.py`
- `scripts/news_signal_poller.py`
