# `src/daytrade_it/interfaces/api/__init__.py`

> 기준 커밋 `a5f240c` · 61줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
FastAPI 패키지의 재수출 모듈이다. 앱·의존성·미들웨어·공용 스키마 이름을 한곳에 모은다(`__init__.py:14-36`). 로직은 없지만 `main` 을 임포트하므로(`__init__.py:26`) 이 패키지의 어떤 하위 모듈을 임포트해도 `main.py:373` 의 `app = create_app()` 이 실행된다. gpt-quant-v2 레거시 API 의 일부다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `app`, `create_app` | 재수출 | `main.app`, `main.create_app` | FastAPI 앱/팩토리 |
| `CorrelationIdDep`, `CurrentUserDep`, `DbSessionDep`, `RedisDep`, `SettingsDep`, `MockUser`, `get_current_user`, `get_db_session`, `get_redis`, `get_settings_dependency` | 재수출 | `dependencies.*` | DI 의존성 |
| `RequestLoggingMiddleware`, `TimingMiddleware` | 재수출 | `middleware.*` | 미들웨어 |
| `ErrorResponse`, `HealthResponse`, `PaginatedResponse`, `PaginationParams` | 재수출 | `schemas.*` | 공용 스키마 |

## 데이터 흐름
- **입력**: 패키지 임포트 시 실행. 직접 `from daytrade_it.interfaces.api import …` 하는 코드는 레포에 없다(Grep). 하위 모듈 임포트(`tests/integration/conftest.py:20`, 라우터의 `interfaces.api.dependencies` 임포트)가 이 파일을 먼저 실행한다.
- **처리**: 네 하위 모듈 임포트.
- **출력/부작용**: `main` 임포트로 인한 `get_settings()` 평가와 앱 생성.
- **외부 의존**: 하위 모듈.

## 상태·동시성
없음(부작용은 `main.py` 의 모듈 전역 `app`).

## 에러 처리
없음. 설정 로드 실패 시 임포트 예외가 그대로 전파된다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:26` | 패키지 `__init__` 이 `main` 을 임포트해 `routers/*` 가 `interfaces.api.dependencies` 를 임포트할 때마다 앱 생성이 따라온다(`main.py:373`). 순환 임포트 여지(`main._register_routers` → `routers` → `interfaces.api` 패키지)가 있으나 `_register_routers` 가 함수 안 지연 임포트라 현재는 깨지지 않는다(`main.py:364`) | `__init__` 에서 `main` 재수출을 빼고 `main:app` 을 직접 참조하게 한다 |

## 테스트
직접 다루는 테스트는 없다. 통합 테스트(`tests/integration/conftest.py:20`)가 간접 실행한다.

## 관련
- [`main.py`](main.py.md), [`dependencies.py`](dependencies.py.md), [`middleware.py`](middleware.py.md), [`schemas.py`](schemas.py.md)
