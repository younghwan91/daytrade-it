# `src/daytrade_it/interfaces/api/dependencies.py`

> 기준 커밋 `a5f240c` · 115줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
FastAPI 라우터가 `Annotated[..., Depends(...)]` 로 주입받는 의존성(설정·DB 세션·Redis·현재 사용자·상관 ID)을 정의한다. 인증은 항상 같은 `MockUser` 를 돌려주는 자리표시자다(`dependencies.py:83-97`). gpt-quant-v2 레거시 API 의 일부로, 이를 쓰는 라우터들도 DB 를 실제로 조회하지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MockUser` | pydantic class | `id, username, email, is_active, roles` 고정 기본값 (`dependencies.py:14-21`) | 인증 자리표시자 사용자 |
| `get_settings_dependency` / `SettingsDep` | function / Annotated | `() -> Settings` (`dependencies.py:24-33`) | `get_settings()` 위임 |
| `get_db_session` / `DbSessionDep` | async generator / Annotated | `(request) -> AsyncGenerator[Any]` (`dependencies.py:36-62`) | `app.state.db_session_factory` 세션을 열고 정상 종료 시 commit, 예외 시 rollback. 팩토리가 없으면 `None` 을 yield |
| `get_redis` / `RedisDep` | async function / Annotated | `(request) -> Any` (`dependencies.py:65-80`) | `app.state.redis` 또는 `None` |
| `get_current_user` / `CurrentUserDep` | async function / Annotated | `() -> MockUser` (`dependencies.py:83-100`) | 항상 `MockUser()` |
| `get_correlation_id` / `CorrelationIdDep` | function / Annotated | `(request) -> str\|None` (`dependencies.py:103-115`) | 미들웨어가 넣은 `request.state.correlation_id` |

## 데이터 흐름
- **입력**: 라우터 파라미터 주입. 사용처: `routers/news.py:14-18`, `routers/portfolio.py:13-17`, `routers/signals.py:14-18`, `routers/trades.py:14-18`, `routers/models.py:11-14`, 재수출 `api/__init__.py:14-25`.
- **처리**: `request.app.state` 의 `db_session_factory`·`redis` 와 `request.state.correlation_id` 를 읽는다. 세션은 `async with` 로 열어 요청 종료 후 commit.
- **출력/부작용**: 요청마다 DB 세션 1개(팩토리가 있을 때) — 모든 요청(GET 포함)에 `commit()` 을 호출한다(`dependencies.py:56`).
- **외부 의존**: `fastapi`, `pydantic`, `daytrade_it.shared.config.settings`.

## 상태·동시성
요청 범위 세션만 만든다. 모듈 전역 상태 없음.

## 에러 처리
`get_db_session` 은 요청 처리 중 예외가 나면 rollback 후 재전파한다(`dependencies.py:57-59`). 그 밖에는 예외 처리 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `dependencies.py:83-97` | 인증이 무조건 통과한다. 현재 이 의존성을 쓰는 라우터는 실데이터·주문에 연결돼 있지 않아 영향이 없지만, 라우터에 주문 로직을 배선하면 즉시 무인증 주문 경로가 된다(`main.py:158-162` 는 JWT 필수라고 문서화) | 배선 전 실제 인증을 구현하거나, 자리표시자 상태에서는 운영 환경에서 앱 시작을 막는다 |
| 2 | Low | `dependencies.py:48-51` | 세션 팩토리가 없으면 `None` 을 주입해, 실제 DB 조회를 구현한 뒤에는 `AttributeError` 가 500 으로 나간다 | 팩토리 부재 시 `InfrastructureError`(→503, `main.py:286-308`)를 던진다 |

## 테스트
직접 다루는 단위 테스트는 없다. 통합 테스트(`tests/integration/test_api_*.py`)가 라우터를 통해 간접 실행한다. `MockUser`·`get_db_session` 을 직접 참조하는 테스트는 없다(Grep).

## 관련
- [`main.py`](main.py.md), [`middleware.py`](middleware.py.md)
- `../../../../../../src/daytrade_it/shared/config/settings.py`
