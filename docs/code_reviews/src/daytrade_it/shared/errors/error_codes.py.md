# `src/daytrade_it/shared/errors/error_codes.py`

> 기준 커밋 `a5f240c` · 133줄 · 계층: shared · 실매매 경로: 간접

## 역할
`GPTQ-NNN` 형식의 오류 코드 문자열 상수와 코드 → 설명 사전을 둔다(`error_codes.py:3-133`). 예외 클래스의 기본 `error_code` 와, 호출자가 같은 예외 클래스 안에서 원인을 구분할 때(`TIINGO_RATE_LIMIT`, `DATABASE_CONNECTION_ERROR` 등) 쓴다. 대역 구분은 1xx 설정, 2xx 검증, 3xx 도메인, 4xx 인프라, 5xx 외부 API, 6xx 브로커다. Polygon·OpenAI·Tiingo 코드는 gpt-quant-v2 유래이고, Toss·DART 코드(`:52-55`)는 KRX 이전 때 추가됐다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `CONFIG_*` | const | `GPTQ-100`~`105` (`:4-9`) | 설정 |
| `VALIDATION_*` | const | `GPTQ-200`~`206` (`:12-18`) | 검증 |
| `DOMAIN_ERROR` 외 7개 | const | `GPTQ-300`~`307` (`:21-28`) | 도메인 |
| `INFRASTRUCTURE_ERROR`·`DATABASE_*`·`CACHE_*`·`MESSAGE_QUEUE_ERROR` | const | `GPTQ-400`~`420` (`:31-38`) | 인프라 |
| `EXTERNAL_API_ERROR`·`POLYGON_*`·`OPENAI_*`·`TIINGO_*`·`TOSS_NEWS_*`·`DART_*` | const | `GPTQ-500`~`541` (`:41-55`) | 외부 API |
| `BROKER_ERROR` 외 7개 | const | `GPTQ-600`~`607` (`:58-65`) | 브로커 |
| `ERROR_DESCRIPTIONS` | `dict[str, str]` | (`:69-128`) | 코드 → 영문 설명 |
| `get_error_description` | function | `(error_code: str) -> str` (`:131-133`) | 없는 코드는 `"Unknown error code: …"` |

## 데이터 흐름
- **입력**: `infrastructure/external/dart_client.py:176`, `toss_news_client.py:176`, `quant_airflow_db_client.py:364`, `:385`, `:422`, `:437`, `openai_client.py:361`, `:486`, `:511`, `:522`, `:533`, `tiingo_client.py:280`, `:330`, `polygon_client.py:643`, `:655`, `:686`, `:718`, `:890`, 그리고 `exceptions.py` 각 클래스의 `error_code` 클래스 속성.
- **처리**: 상수 조회.
- **출력/부작용**: 없음.
- **외부 의존**: 없음.

## 상태·동시성
`ERROR_DESCRIPTIONS` 는 모듈 전역 가변 dict 지만 쓰는 곳이 없다.

## 에러 처리
해당 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `error_codes.py:69-128` / `exceptions.py:20` | 기본 예외 코드 `GPTQ-000` 이 사전에 없어 `get_error_description("GPTQ-000")` 이 "Unknown" 을 돌려준다. | 항목 추가. |
| 2 | Low | `error_codes.py:131-133`, `:69-128` | `get_error_description`·`ERROR_DESCRIPTIONS` 를 쓰는 곳이 `src/`·`scripts/`·`tests/` 에 없다(Grep). 대부분 코드(예: `POSITION_NOT_FOUND`, `MARKET_CLOSED`, `MESSAGE_QUEUE_ERROR`)도 미사용이다. | 미사용 상수 정리 여부 결정. |
| 3 | Low | `error_codes.py:55` | `DART_QUOTA_EXCEEDED` 코드에 대응하는 이 레포 예외 클래스가 없다. DART 한도 초과는 라이브러리 예외 `krx_news_client.DartQuotaExceededError` 가 그대로 올라온다(`dart_client.py:24`, `:158`). | 코드를 지우거나 래핑 시 이 코드를 쓴다. |

## 테스트
전용 테스트 없음. 코드 값 중복(두 상수가 같은 문자열) 검사가 없다 — 현재는 중복 없음(`grep | sort | uniq -d` 로 확인).

## 관련
- [`exceptions.py`](exceptions.py.md), [`__init__.py`](__init__.py.md)
