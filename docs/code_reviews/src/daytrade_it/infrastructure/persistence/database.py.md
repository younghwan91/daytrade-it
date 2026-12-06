# `src/daytrade_it/infrastructure/persistence/database.py`

> 기준 커밋 `a5f240c` · 154줄 · 계층: infrastructure · 실매매 경로: 간접(데몬의 신호 저장·중복 확인)

## 역할
async SQLAlchemy 엔진·세션 팩토리를 감싼 `DatabaseManager` 와, 전역 싱글턴 편의 함수(`get_database_manager`, `get_session`, `init_db`)를 정의한다(`database.py:1-154`). 크론 데몬은 `DatabaseManager(database_url=os.environ["GPTQ_DATABASE_URL"])` 로 gptquant DB 에 붙어(`scripts/news_signal_poller.py:668`) `UnitOfWork` 를 통해 신호 중복 확인과 저장을 한다(`:358-363`, `:495-497`). `--paper` 모드에서는 DB 를 쓰지 않는다(`news_signal_poller.py:39-40`). 전역 편의 함수와 `drop_db` 는 패키지 밖에서 호출되지 않는다(Grep `get_database_manager|get_session(|.drop_db|.init_db`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DEFAULT_DATABASE_URL` | 상수 | `"postgresql+asyncpg://postgres:postgres@localhost:5432/gpt_quant"` | 기본 DSN(`:16`) | <!-- pragma: allowlist secret -->
| `DatabaseManager` | class | `__init__(database_url=DEFAULT, echo=False, pool_size=5, max_overflow=10)` | `pool_pre_ping=True`, `expire_on_commit=False`, `autoflush=False`(`:19-50`) |
| `DatabaseManager.engine`, `.session_factory` | property | — | `:52-60` |
| `DatabaseManager.get_session` | async CM | `() -> AsyncSession` | 예외 시 rollback, 항상 close, commit 은 하지 않음(`:62-80`) |
| `DatabaseManager.init_db` / `drop_db` | async | `() -> None` | `Base.metadata.create_all` / `drop_all`(`:82-96`) |
| `DatabaseManager.close` | async | `() -> None` | `engine.dispose()`(`:98-100`) |
| `get_database_manager` | 함수 | `(database_url=DEFAULT, echo=False) -> DatabaseManager` | 전역 싱글턴(`:107-123`) |
| `get_session` | async CM | `(database_url=DEFAULT)` | 싱글턴 세션(`:126-144`) |
| `init_db` | async 함수 | `(database_url=DEFAULT)` | 싱글턴으로 테이블 생성(`:147-154`) |

## 데이터 흐름
- **입력**: DSN 문자열(데몬은 env `GPTQ_DATABASE_URL`). 생성처 `scripts/news_signal_poller.py:668`. `unit_of_work.py:93` 이 `session_factory` 를 쓴다.
- **처리**: `create_async_engine`(`:38-44`) → `async_sessionmaker`(`:45-50`).
- **출력/부작용**: DB 커넥션 풀(기본 5+10). `init_db`/`drop_db` 는 DDL 을 실행한다. 스키마의 정본은 alembic 이다(`alembic/env.py:20`, `alembic/versions/20260913_1943_…py`).
- **외부 의존**: SQLAlchemy asyncio, asyncpg 드라이버(DSN 스킴), env `GPTQ_DATABASE_URL`(데몬).

## 상태·동시성
모듈 전역 `_db_manager`(`:104`)는 처음 호출한 `database_url` 로 고정된다(`:120-123`). 엔진·풀은 async 이며 하나의 이벤트 루프에서 써야 한다(SQLAlchemy asyncio 일반 제약). 데몬은 프로세스당 `DatabaseManager` 한 개를 만든다.

## 에러 처리
`get_session` 은 예외 시 rollback 후 다시 던지고 항상 close 한다(`:73-80`). 재시도는 없다. 끊긴 커넥션은 `pool_pre_ping` 으로 걸러진다(`:43`). 데몬은 DB 예외를 잡아 로그 후 해당 쌍을 건너뛴다(`news_signal_poller.py:367-369,498-500`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `database.py:16,24,108,127,147` | 모든 진입점의 기본 DSN 이 `localhost:5432/gpt_quant`, 계정 `postgres:postgres` 다. 호출자가 URL 을 빠뜨리면 오류 대신 로컬 기본 DB 에 조용히 붙는다. (기본 개발용 값이라 비밀은 아니다.) | 기본값을 없애고 설정(`GPTQ_DATABASE_URL`)을 필수로 한다. |
| 2 | Low | `database.py:120-123` | `get_database_manager` 는 두 번째부터 인자로 받은 `database_url` 을 무시하고 첫 인스턴스를 돌려준다. 다른 DB 를 요청해도 경고가 없다. 현재 패키지 밖 호출자는 없다. | URL 이 다르면 예외를 던지거나 함수를 제거한다. |
| 3 | Low | `database.py:90-96` | 가드 없는 `drop_db` 가 공개 메서드로 있다. 호출처는 없다. | 삭제하거나 테스트 DB 전용 가드를 둔다. |

## 테스트
직접 테스트 없음. `tests/unit/scripts/test_news_signal_poller.py:373,460` 이 `DatabaseManager` 를 대체 객체로 바꾼다. `tests/e2e/` 는 서버가 있어야 한다(CLAUDE.md).
비어 있는 시나리오: 세션 예외 시 rollback, 싱글턴 URL 불일치.

## 관련
- `src/daytrade_it/infrastructure/persistence/unit_of_work.py`, `models.py`
- `scripts/news_signal_poller.py`, `alembic/env.py`
