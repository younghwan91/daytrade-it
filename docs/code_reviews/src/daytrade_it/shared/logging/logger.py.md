# `src/daytrade_it/shared/logging/logger.py`

> 기준 커밋 `a5f240c` · 403줄 · 계층: shared · 실매매 경로: 간접

## 역할
structlog + 표준 `logging` 을 묶어 JSON(또는 컬러 콘솔) 구조화 로그를 설정하고, correlation ID 컨텍스트 변수와 ASGI 요청 로깅 미들웨어를 제공한다(`logger.py:1-403`). 뉴스 데몬(`scripts/news_signal_poller.py:104`), 진입 필터(`application/signals/entry_filter.py:53`), 뉴스 폴러(`infrastructure/external/news_poller.py:37`), Anthropic 판정기(`infrastructure/external/anthropic_client.py:45`) 등이 모듈 전역에서 `get_logger(__name__)` 를 부르므로, 크론 데몬 로그(`data/news_signal_daemon.log`)의 형식이 이 파일로 정해진다. `configure_logging` 을 명시 호출하는 곳은 없다 — 첫 `get_logger` 가 기본값(INFO, json, stdout, 파일 없음)으로 자동 설정한다(`:228-230`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `correlation_id_ctx` | `ContextVar[str \| None]` | (`:21`) | 요청 추적 ID |
| `LogFormat` | type alias | `Literal["json","console"]` (`:26`) | |
| `configure_logging` | function | `(level="INFO", format="json", log_file=None, max_bytes=10MB, backup_count=5) -> None` (`:105-211`) | structlog·루트 로거 설정, 기존 루트 핸들러 제거 |
| `get_logger` | function | `(name=None) -> structlog.stdlib.BoundLogger` (`:214-232`) | 미설정이면 자동 설정 |
| `generate_correlation_id` | function | `() -> str` (`:235-237`) | uuid4 |
| `get_correlation_id` / `set_correlation_id` | function | (`:240-247`) | |
| `correlation_id_context` | contextmanager | `(correlation_id=None) -> Iterator[str]` (`:250-270`) | 블록 안에서만 설정, 종료 시 복원 |
| `bind_context` / `unbind_context` / `clear_context` | function | (`:273-299`) | `structlog.contextvars` 래퍼 |
| `LoggingMiddleware` | ASGI middleware | `LoggingMiddleware(app)` (`:303-388`) | `X-Correlation-ID` 읽기/생성·응답 헤더 추가·시작/완료 로그 |

## 데이터 흐름
- **입력**: `get_logger` 호출자 — `scripts/news_signal_poller.py:102-104`, `application/signals/entry_filter.py:51-53`, `application/replay/day_replay.py:44`, `application/trading/auto_trader.py:88`, `infrastructure/external/{dart_client:32, toss_news_client:44, anthropic_client:43, news_poller:30, quant_airflow_db_client:44, openai_client:27, polygon_client:43, tiingo_client:21}.py`, `interfaces/mcp/mcp_server.py:34`. `LoggingMiddleware` 는 호출자가 없다 — API 는 `interfaces/api/middleware.py:17` 의 `RequestLoggingMiddleware` 를 쓴다(`interfaces/api/main.py:196`).
- **처리**: `configure_logging` → `structlog.configure(processors=[filter_by_level, *shared, wrap_for_formatter])`(`:132-142`) → `ProcessorFormatter(foreign_pre_chain=[…], processors=[remove_processors_meta, JSONRenderer 또는 ConsoleRenderer])`(`:146-165`) → 루트 로거 레벨 설정, **기존 핸들러 전부 제거**(`:172`), stdout 핸들러 추가(`:175-178`), 선택적 RotatingFileHandler(`:181-203`) → httpx/httpcore/uvicorn 로거 WARNING(`:206-209`).
- **출력/부작용**: stdout(크론은 `data/news_signal_daemon.log` 로 리다이렉트, `deploy/crontab.simnode:19`), 선택적 로그 파일(부모 디렉터리 생성, `:94`). 전역 상태 `_configured`, 루트 로거 핸들러 교체. 타임스탬프는 `TimeStamper(fmt="iso")` 기본(UTC, `Z` 접미) — 데몬 로그 실측 `"timestamp": "2026-10-22T01:27:30.486589Z"`.
- **외부 의존**: `structlog`(`pyproject.toml:50` `>=24.1.0`, 잠금 26.1.0), `starlette`(미들웨어 지연 임포트, `:327`). `LoggingSettings`(`GPTQ_LOG_*`)는 읽지 않는다.

## 상태·동시성
모듈 전역 `_configured`(`:24`)와 루트 로거 핸들러. 락이 없어 여러 스레드가 동시에 첫 `get_logger` 를 부르면 `configure_logging` 이 두 번 돌 수 있다(핸들러를 먼저 비우므로 결과는 같다). correlation ID 는 `ContextVar` 라 asyncio 태스크별로 격리된다. `LoggingMiddleware` 는 `finally` 에서 `clear_context()` 로 structlog 컨텍스트 변수 전체를 지운다(`:386-388`).

## 에러 처리
`LoggingMiddleware` 는 하위 앱 예외를 로그 후 다시 던진다(`:378-385`). 그 밖에 처리 없음. 파일 핸들러 생성 실패(권한 등)는 그대로 올라간다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `logger.py:132-142`, `:161-165` | 실제 설정 체인에 `format_exc_info`(또는 `dict_tracebacks`)가 없다. 그래서 `logger.exception(...)` 의 `exc_info=True` 가 JSONRenderer 에 그대로 넘어가 `"exc_info": true` 로만 찍히고 트레이스백이 사라진다. 표준 `logging` 기록은 `exc_info` 튜플의 repr(예외 타입·메시지)만 남는다. `format_exc_info` 가 들어 있는 `_get_json_processors`·`_get_console_processors`(`:65-84`)는 어디서도 호출되지 않는다. 런타임 데몬 로그 `data/news_signal_daemon.log` 실측: `"exc_info": true` 105건(`news_signal_poller: scoring failed` 101, `auto_trader: positions lookup failed` 3, `entry filter failed` 1), `Traceback (most recent call last)` 0건. 데몬의 `logger.exception` 12곳(`scripts/news_signal_poller.py:368`~`:852`)이 원인 정보 없이 기록된다. | `ProcessorFormatter` 의 `processors` 에 `structlog.processors.format_exc_info` 를 렌더러 앞에 넣고(foreign·structlog 둘 다 적용), 쓰이지 않는 `_get_*_processors` 는 지운다. 트레이스백이 남는지 단위 테스트를 추가한다. |
| 2 | Medium | `logger.py:228-230`, `:172` | `get_logger` 첫 호출(모듈 임포트 시점)이 `configure_logging()` 을 부르고, 그 함수가 루트 로거 핸들러를 모두 지운다. 스크립트가 `logging.basicConfig` 등으로 먼저 설정한 핸들러가 이 패키지 모듈을 임포트하는 순간 사라진다. | 자동 설정은 핸들러가 없을 때만 하거나, 진입점에서 명시 호출하게 한다. |
| 3 | Medium | `logger.py:105-211` | `shared/config/settings.py:588-634` 의 `LoggingSettings`(`GPTQ_LOG_LEVEL`·`FORMAT`·`FILE`·`ROTATION`·`RETENTION`)를 아무 곳도 이 함수에 넘기지 않는다(Grep `configure_logging` — 정의 외 호출 없음). `.env.example:102-104` 에 적힌 로그 설정은 효과가 없고 레벨은 항상 INFO 다. | 진입점에서 `configure_logging(**settings.logging)` 를 호출하거나 설정 필드를 지운다. |
| 4 | Low | `logger.py:39-48`, `:155-160` | `_add_caller_info` 는 `foreign_pre_chain` 에만 있어 structlog 로 남긴 로그에는 module/function/line 이 붙지 않는다. | 필요하면 `CallsiteParameterAdder` 를 공유 체인에 넣는다. |
| 5 | Low | `logger.py:332-334`, `:363-368` | 클라이언트가 보낸 `X-Correlation-ID` 를 검증 없이 로그·응답 헤더에 넣고, 쿼리스트링 전체를 로그에 남긴다. 미들웨어 자체가 미사용이라 현재 영향 없음. | 길이·문자 제한, 민감 쿼리 키 마스킹. |
| 6 | Low | `logger.py:26` vs `settings.py:54-59` | 설정의 `LogFormat` 은 `json/text/console` 3종인데 여기는 `json/console` 2종이다. `"text"` 는 컬러 콘솔로 처리된다(`:146-151`). | 한쪽으로 맞춘다. |

## 테스트
`shared.logging` 을 직접 다루는 테스트가 없다(Grep `configure_logging`·`LoggingMiddleware`·`correlation` in `tests/` — 해당 없음). 예외 트레이스백 렌더링, 루트 핸들러 교체, correlation ID 전파 시나리오가 비어 있다.

## 관련
- [`__init__.py`](__init__.py.md)
- [`shared/config/settings.py`](../config/settings.py.md) (`LoggingSettings`)
- `scripts/news_signal_poller.py:102-104`, `deploy/crontab.simnode:19`
- `src/daytrade_it/interfaces/api/middleware.py:17` (실사용 요청 로깅 미들웨어)
