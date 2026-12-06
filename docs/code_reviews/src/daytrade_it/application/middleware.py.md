# `src/daytrade_it/application/middleware.py`

> 기준 커밋 `a5f240c` · 175줄 · 계층: application · 실매매 경로: 아니오

## 역할
`bus.py` 의 `CommandBus`·`QueryBus` 에 끼우는 미들웨어(`LoggingMiddleware`·`ValidationMiddleware`·`TimingMiddleware`)를 정의한다. gpt-quant-v2 유래(이력 `62fdab8` 하나)이며 버스 자체가 미사용이라 이 미들웨어도 쓰이지 않는다. 이름이 같은 `TimingMiddleware`(`interfaces/api/middleware.py:66`)·`LoggingMiddleware`(`shared/logging/logger.py:303`)는 별개의 HTTP 미들웨어다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `NextHandler` | 타입 별칭 | `Callable[[Any], Awaitable[Any]]` | 체인 다음 단계 (`middleware.py:18`) |
| `Middleware` | ABC | `async __call__(message, next_handler) -> Any` | 미들웨어 기반 (`middleware.py:21-44`) |
| `LoggingMiddleware` | 클래스 | `__init__(log_level=INFO)` | 실행 전 메시지 JSON, 성공/실패 로그 (`middleware.py:47-95`) |
| `ValidationMiddleware` | 클래스 | — | `model_validate(model_dump())` 재검증, 실패 시 `ValueError` (`middleware.py:98-119`) |
| `TimingMiddleware` | 클래스 | `__init__(slow_threshold_ms=1000, log_level=DEBUG)` | 소요 시간 로그, 임계 초과 시 WARNING (`middleware.py:122-175`) |

## 데이터 흐름
- **입력**: `bus.py:8` 이 `Middleware`·`NextHandler` 를 import 한다. 구체 미들웨어를 쓰는 곳은 없다(Grep 결과 이 파일 밖 참조는 동명의 HTTP 미들웨어뿐).
- **처리**: 각 `__call__` 이 메시지를 받아 전/후 처리 후 `next_handler(message)` 를 await 한다.
- **출력/부작용**: 로그만. `LoggingMiddleware` 는 메시지 전체를 `model_dump_json()` 으로 로그에 남긴다(`middleware.py:76`).
- **외부 의존**: `pydantic.ValidationError`, `logging`, `time.perf_counter`.

## 상태·동시성
설정값(`log_level`, `slow_threshold_ms`)만 보관한다. 가변 공유 상태 없음.

## 에러 처리
`LoggingMiddleware` 는 예외를 `logger.exception` 으로 남기고 다시 던진다(`middleware.py:88-95`). `ValidationMiddleware` 는 `ValidationError` 를 `ValueError` 로 감싸 던진다(`middleware.py:114-117`). `TimingMiddleware` 는 `finally` 로 시간만 기록하고 예외는 전파한다(`middleware.py:157-175`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `middleware.py:113` | `model_validate(model_dump())` 왕복은 alias 를 쓰는 필드(`populate_by_name` 미설정)나 직렬화기가 값을 바꾸는 필드에서 정상 메시지도 실패시킬 수 있다. 또 pydantic 모델은 생성 시 이미 검증되므로 frozen 모델에서는 대부분 중복 작업이다. | `model_dump(by_alias=True)` 를 쓰거나 미들웨어 자체를 없앤다. |
| 2 | Low | `middleware.py:71-77` | 메시지 전체를 INFO 로 직렬화해 남긴다. 명령에 토큰·계좌 정보가 들어가면 로그로 샌다. | 필드 화이트리스트나 길이 제한을 둔다. |
| 3 | Low | `middleware.py:15-16` | `TMessage`·`TResult` TypeVar 가 선언만 되고 쓰이지 않는다. | 지운다. |

## 테스트
`tests/` 에 이 모듈을 import 하는 테스트가 없다. 예외 전파, 느린 실행 경고, 재검증 실패 시나리오가 비어 있다.

## 관련
- [`bus.py`](bus.py.md), [`base.py`](base.py.md)
- `src/daytrade_it/interfaces/api/middleware.py` (동명 HTTP 미들웨어, 별개)
