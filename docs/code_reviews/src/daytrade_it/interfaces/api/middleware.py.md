# `src/daytrade_it/interfaces/api/middleware.py`

> 기준 커밋 `a5f240c` · 85줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
Starlette `BaseHTTPMiddleware` 두 개를 정의한다. `RequestLoggingMiddleware` 는 요청마다 상관 ID 를 정해 `request.state`·structlog contextvars·응답 헤더에 싣고 시작/완료를 로그한다. `TimingMiddleware` 는 처리 시간을 `X-Response-Time` 헤더로 붙인다. `create_app` 이 등록한다(`main.py:195-196`). gpt-quant-v2 레거시 API 의 일부다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `RequestLoggingMiddleware` | class | `dispatch(request, call_next) -> Response` (`middleware.py:17-63`) | `X-Correlation-ID` 헤더 값 또는 새 UUID4 를 상관 ID 로 사용 |
| `TimingMiddleware` | class | `dispatch(request, call_next) -> Response` (`middleware.py:66-85`) | `perf_counter` 기준 ms 를 `X-Response-Time: 12.34ms` 로 |

## 데이터 흐름
- **입력**: 모든 HTTP 요청. 등록: `main.py:195-196`. 재수출: `api/__init__.py:27-30`.
- **처리**: 상관 ID 결정(`middleware.py:30-33`) → `request.state.correlation_id` 설정 → `structlog.contextvars.clear_contextvars()` 후 바인딩(`middleware.py:37-38`) → "Request started" 로그(메서드·경로·쿼리·클라이언트 IP) → `call_next` → 응답 헤더 설정 → "Request completed" 로그.
- **출력/부작용**: 응답 헤더 `X-Correlation-ID`, `X-Response-Time`; structlog 로그; contextvars 변경.
- **외부 의존**: `starlette`, `structlog`.

## 상태·동시성
structlog contextvars 는 요청(태스크) 단위 컨텍스트에 바인딩된다. 모듈 전역 가변 상태 없음.

## 에러 처리
없음. `call_next` 가 예외를 던지면 "Request completed" 로그와 헤더 설정이 건너뛰어지고 예외가 바깥(Starlette `ServerErrorMiddleware`)으로 전파된다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `middleware.py:30-34`, `53` | 클라이언트가 보낸 `X-Correlation-ID` 를 길이·형식 검사 없이 로그 컨텍스트와 응답 헤더에 그대로 쓴다(로그 오염 여지) | 길이 제한과 허용 문자 검사 후 실패 시 새 UUID 를 쓴다 |
| 2 | Low | `middleware.py:50` | 하위 처리에서 처리되지 않은 예외가 나면 완료 로그·상관 ID 헤더가 빠져 추적이 끊긴다 | `try/except` 로 예외를 로그(상관 ID 포함)한 뒤 재전파한다 |
| 3 | Low | `middleware.py:17`, `66` | `BaseHTTPMiddleware` 두 겹은 요청마다 태스크·스트림 래핑 비용이 든다. 현재 트래픽이 없는 레거시 API 라 실영향은 없다 | 순수 ASGI 미들웨어로 바꾸거나 하나로 합친다 |

## 테스트
`X-Correlation-ID`·`X-Response-Time` 를 검사하는 테스트는 `tests/integration/` 에 없다(Grep: `tests/e2e/conftest.py:299` 가 요청 헤더로 `X-Correlation-ID` 를 보낼 뿐 응답 헤더를 검사하지 않는다). 미들웨어 동작은 미검증.

## 관련
- [`main.py`](main.py.md) — 등록 순서(주석이 실제와 반대, main 리뷰 #3)
- [`dependencies.py`](dependencies.py.md) — `get_correlation_id`
