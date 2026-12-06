# `src/daytrade_it/infrastructure/persistence/__init__.py`

> 기준 커밋 `a5f240c` · 58줄 · 계층: infrastructure · 실매매 경로: 간접

## 역할
영속 계층(gptquant DB, async SQLAlchemy)의 재수출 모음이다(`__init__.py:1-58`). 로직은 없다. 데몬은 서브모듈을 직접 임포트하지만(`scripts/news_signal_poller.py:98-100`) 그때도 이 `__init__` 이 먼저 실행되어 모든 하위 모듈(모델·리포지토리·UoW)이 로드된다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DatabaseManager`, `get_database_manager`, `get_session`, `init_db` | 재수출 | `database.py` | `:7-12` |
| `Base`, `BaseRepository`, `PaginationResult` | 재수출 | `models.py`, `base_repository.py` | `:3-6,13-14` |
| `NewsArticleModel`, `PositionModel`, `PriceBarModel`, `TradeModel`, `TradingSignalModel` | 재수출 | `models.py` | `:13-20` |
| `NewsRepository`, `PositionRepository`, `PriceBarRepository`, `SignalRepository`, `TradeRepository` | 재수출 | `repositories.py` | `:21-27` |
| `UnitOfWork`, `get_unit_of_work` | 재수출 | `unit_of_work.py` | `:28-31` |

## 데이터 흐름
- **입력**: 없음(패키지 임포트 시 실행). `from daytrade_it.infrastructure.persistence import …` 형태의 직접 임포트는 src·scripts 에서 찾지 못했다(Grep `persistence import`). 호출자는 서브모듈 경로를 쓴다: `scripts/news_signal_poller.py:98-100`, `interfaces/mcp/tools.py:423`, `application/handlers/{trade_execution,signal_generation,news_analysis}.py`(TYPE_CHECKING), `alembic/env.py:20`.
- **처리**: 하위 모듈 임포트.
- **출력/부작용**: 모듈 로드. `database` 모듈의 전역 `_db_manager` 는 None 으로 초기화될 뿐 엔진은 만들지 않는다(`database.py:104`).
- **외부 의존**: SQLAlchemy(asyncio), asyncpg(DSN 스킴 경유, 미확인).

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
발견 없음.

## 테스트
직접 테스트 없음. 영속 계층 전체에 단위 테스트가 없다(`tests/` 에서 `UnitOfWork`·`DatabaseManager` 는 `tests/unit/scripts/test_news_signal_poller.py:74,176,302,373,460` 에서 대체 객체로 바뀔 뿐이다).

## 관련
- `src/daytrade_it/infrastructure/persistence/database.py`, `models.py`, `base_repository.py`, `repositories.py`, `unit_of_work.py`
- `alembic/versions/20260913_1943_917480f365fd_initial_schema_news_articles_trading_.py`
