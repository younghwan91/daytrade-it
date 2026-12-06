# `src/daytrade_it/interfaces/api/main.py`

> 기준 커밋 `a5f240c` · 373줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
FastAPI 앱 팩토리(`create_app`)와 수명 주기(`lifespan`: async SQLAlchemy 엔진·Redis 연결), 예외 처리기, 라우터 등록, `/health` 엔드포인트를 정의한다. gpt-quant-v2 에서 온 레거시로 제목·설명이 "GPT Quant V2 API"(`main.py:136-173`)이고, 등록된 라우터 4개(signals·trades·portfolio·news)는 모두 DB 조회 없이 빈 결과나 404 를 돌려주는 자리표시자다. 모듈 끝에서 `app = create_app()` 을 임포트 시 실행한다(`main.py:373`). 실행 경로는 `Dockerfile:57` 의 uvicorn CMD 와 README 의 개발용 안내(`README.md:60`)뿐이며 `deploy/crontab.simnode` 나 데몬은 이 앱을 띄우지 않는다(Grep `uvicorn` → `Dockerfile`·`pyproject.toml` 만).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `lifespan` | async context manager | `(app: FastAPI) -> AsyncGenerator[None]` (`main.py:31-91`) | 시작 시 `app.state.db_engine/db_session_factory/redis` 설정, 종료 시 정리 |
| `TAGS_METADATA` | 상수 | list[dict] (`main.py:95-120`) | OpenAPI 태그. `websocket` 태그는 등록된 라우터가 없다 |
| `create_app` | function | `(settings: Settings\|None=None) -> FastAPI` (`main.py:123-244`) | CORS·Timing·RequestLogging 미들웨어, 예외 처리기, 라우터, `/health` 등록 |
| `health_check` | GET `/health` | `(request) -> HealthResponse` (`main.py:205-242`) | `SELECT 1`·Redis `ping` 으로 상태 문자열 산출. 전체 `status` 는 항상 `"healthy"` |
| `_register_exception_handlers` | function | `(app) -> None` (`main.py:247-356`) | `ValidationError`→400, `DomainError`→422, `InfrastructureError`→503, `ExternalAPIError`→502, `GptQuantError`→500 |
| `_register_routers` | function | `(app) -> None` (`main.py:359-369`) | `/api/v1/{signals,trades,portfolio,news}` 등록. `models` 라우터는 등록하지 않는다 |
| `app` | 모듈 전역 | `create_app()` (`main.py:373`) | uvicorn 대상 |

## 데이터 흐름
- **입력**: `uvicorn daytrade_it.interfaces.api.main:app`(`Dockerfile:57`, `README.md:60`), `tests/integration/conftest.py:20`·`:127`(`create_app(settings=settings_override)` + `ASGITransport`), `api/__init__.py:26` 재수출.
- **처리**: `create_app` → `app.state.settings = settings`(`main.py:183`) → 미들웨어 등록(`main.py:186-196`) → 예외 처리기 → 라우터 → `/health`. 첫 요청 전 `lifespan` 이 `get_settings()` 로 DB URL·풀 설정을 읽어 `create_async_engine` 을 만들고(`main.py:38-58`), `redis.from_url(...).ping()` 을 시도(`main.py:64-78`).
- **출력/부작용**: `app.state` 전역(`db_engine`, `db_session_factory`, `redis`, `settings`), 로그(`structlog`, `main.py:28`), JSON 오류 응답(`ErrorResponse`).
- **외부 의존**: `fastapi`, `structlog`, `sqlalchemy.ext.asyncio`, `redis.asyncio`. 설정 필드 `settings.database.{url,echo,pool_size,pool_overflow,pool_timeout}`, `settings.redis.{url,max_connections,socket_timeout,socket_connect_timeout}`, `settings.security.cors_origins`, `settings.env`. 환경 변수 접두사 `GPTQ_DATABASE_`, `GPTQ_REDIS_`, `GPTQ_`(`src/daytrade_it/shared/config/settings.py:89`, `:141`, `:677`).

## 상태·동시성
- `app.state` 에 연결 풀·Redis 클라이언트를 둔다. 수명은 `lifespan` 범위. 락 없음(풀 자체가 동시성 관리).
- 임포트 시 `create_app()` 이 실행되므로 `daytrade_it.interfaces.api` 의 어떤 하위 모듈을 임포트해도 `get_settings()` 가 평가된다(`main.py:373`, `api/__init__.py:26`).

## 에러 처리
- `lifespan` 의 DB·Redis 초기화 실패는 경고 로그 후 삼킨다(`main.py:60-61`, `77-78`). `create_async_engine` 은 연결하지 않으므로 DB 가 내려가 있어도 "initialized" 가 로그된다.
- `/health` 는 DB·Redis 예외를 `"error"` 문자열로 바꾼다(`main.py:225-234`).
- 예외 처리기는 `InfrastructureError`·`ExternalAPIError`·`GptQuantError` 의 상세를 숨기고 일반 메시지로 응답한다(`main.py:303-304`, `327-328`, `351-352`). 처리기 조회는 예외 클래스 MRO 기준이라 등록 순서와 무관하다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `main.py:38`, `main.py:183` | `lifespan` 이 `app.state.settings` 가 아니라 `get_settings()` 를 다시 읽는다. `create_app(settings=override)` 로 넘긴 DB·Redis 설정이 연결 생성에 쓰이지 않는다 — 통합 테스트 픽스처(`tests/integration/conftest.py:127`)의 override 도 DB URL 에는 효과가 없다 | `settings = app.state.settings` 를 쓴다 |
| 2 | Low | `main.py:158-168`, `src/daytrade_it/interfaces/api/dependencies.py:83-97` | OpenAPI 설명은 "All endpoints require authentication via JWT"·속도 제한을 명시하지만 인증은 항상 `MockUser` 를 돌려주는 자리표시자이고 속도 제한 미들웨어도 없다. `Dockerfile:57` 은 `0.0.0.0:8000` 에 바인딩한다. 현재 라우터가 실데이터·주문에 연결돼 있지 않아 영향은 작지만, 라우터를 배선하는 순간 무인증 주문 API 가 된다 | 문서 문구를 실제와 맞추고, 라우터 배선 전에 인증을 구현한다 |
| 3 | Low | `main.py:194-196` | 주석 "first added = outermost" 는 Starlette 동작과 반대다(`add_middleware` 는 목록 앞에 삽입하므로 마지막에 추가한 `RequestLoggingMiddleware` 가 가장 바깥). CORS 가 가장 안쪽이라 처리되지 않은 500 응답에는 CORS 헤더가 붙지 않는다 | 주석을 고치고 CORS 를 마지막에 추가해 가장 바깥에 둔다 |
| 4 | Low | `main.py:236-242` | 전체 `status` 가 DB·Redis 상태와 무관하게 항상 `"healthy"` 다 | 의존성 상태에 따라 `degraded` 등을 돌려준다 |
| 5 | Low | `main.py:364-369` | `routers/models.py` 가 존재하고 `routers/__init__.py:17` 에서 임포트되지만 등록되지 않는다(죽은 코드). `TAGS_METADATA` 의 `websocket` 태그도 대응 라우터가 없다(`main.py:112-115`) | 등록하거나 파일·태그를 정리한다 |
| 6 | Low | `main.py:373` | 임포트 부작용으로 앱을 만든다. 설정 검증 오류가 있으면 `daytrade_it.interfaces.api` 하위 모듈 임포트 자체가 실패한다 | uvicorn `--factory` 와 `create_app` 을 쓰고 전역 `app` 을 없앤다 |

## 테스트
- `tests/integration/test_health.py`(9건), `test_api_signals.py`(17), `test_api_trades.py`(14), `test_api_portfolio.py`(17), `test_api_news.py`(3) — `tests/integration/conftest.py:106-135` 의 `async_client` 픽스처로 `create_app` 을 쓴다.
- `tests/e2e/` 는 떠 있는 서버가 필요하다(CLAUDE.md: 없으면 31건 ConnectError).
- 비어 있는 시나리오: 예외 처리기 5종의 상태 코드·본문, 설정 override 가 lifespan 에 반영되는지(#1), CORS 헤더, 미들웨어 순서.

## 관련
- [`middleware.py`](middleware.py.md), [`dependencies.py`](dependencies.py.md), [`schemas.py`](schemas.py.md), [`__init__.py`](__init__.py.md)
- [`routers/signals.py`](routers/signals.py.md), [`routers/trades.py`](routers/trades.py.md), [`routers/portfolio.py`](routers/portfolio.py.md), [`routers/news.py`](routers/news.py.md), [`routers/models.py`](routers/models.py.md)
- `../../../../../../src/daytrade_it/shared/errors/exceptions.py` — 예외 계층
- `../../../../../../Dockerfile`
