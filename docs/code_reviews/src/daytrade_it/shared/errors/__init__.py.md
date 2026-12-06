# `src/daytrade_it/shared/errors/__init__.py`

> 기준 커밋 `a5f240c` · 51줄 · 계층: shared · 실매매 경로: 간접

## 역할
예외 계층(`exceptions.py`)과 오류 코드 모듈(`error_codes`)을 다시 내보내는 패키지 진입점이다(`__init__.py:3-51`). 계층 이름(`GptQuantError`, `GPTQ-xxx` 코드)은 gpt-quant-v2 유래지만 패키지는 현역이다 — 키움 브로커가 `BrokerError`·`OrderRejectedError` 를 이 경로로 임포트한다(`infrastructure/brokers/kiwoom_broker.py:106`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `error_codes` | module | (`:3`) | `GPTQ-xxx` 상수 |
| `GptQuantError` | exception | 기본 | GPTQ-000 |
| `ConfigurationError` | exception | GPTQ-1xx | |
| `ValidationError` | exception | GPTQ-2xx | pydantic `ValidationError` 와 이름 같음 |
| `DomainError`, `InsufficientFundsError`, `InvalidSignalError`, `RiskLimitExceededError` | exception | GPTQ-3xx | |
| `InfrastructureError`, `DatabaseError`, `CacheError` | exception | GPTQ-4xx | |
| `ExternalAPIError`, `PolygonAPIError`, `OpenAIAPIError`, `TiingoAPIError` | exception | GPTQ-5xx | |
| `BrokerError`, `OrderRejectedError`, `InsufficientMarginError` | exception | GPTQ-6xx | |

## 데이터 흐름
- **입력**: 패키지 경로로 임포트하는 곳 — `infrastructure/brokers/kiwoom_broker.py:106`, `infrastructure/brokers/core_paper_broker.py:59`, `infrastructure/external/openai_client.py:26`, `:164`, `infrastructure/external/dart_client.py:30` 외(`shared.errors.exceptions` 를 직접 임포트하는 곳은 [`exceptions.py`](exceptions.py.md) 참고).
- **처리**: 임포트만.
- **출력/부작용**: 없음.
- **외부 의존**: 없음.

## 상태·동시성
없음.

## 에러 처리
해당 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:4-22`, `:24-51` | 현역으로 쓰이는 `TossNewsAPIError`(`exceptions.py:431`)·`DartAPIError`(`exceptions.py:455`)를 내보내지 않는다. 호출자는 `shared.errors.exceptions` 를 직접 임포트한다(`toss_news_client.py:43`, `dart_client.py:31`, `news_poller.py:29`). 반대로 미국 벤더용 `PolygonAPIError`·`TiingoAPIError` 는 내보낸다. | KRX 경로 예외를 `__all__` 에 추가한다. |
| 2 | Low | `__init__.py:21` | `ValidationError` 가 pydantic 의 `ValidationError` 와 이름이 같다. 같은 모듈에서 둘 다 쓰면 가려진다. | 사용처 별칭 임포트로 충분하면 그대로 둔다. |

## 테스트
패키지 자체 테스트 없음. 하위 예외는 `tests/unit/infrastructure/test_toss_news_client.py:24`, `test_sim_broker.py:10` 등이 간접으로 쓴다.

## 관련
- [`exceptions.py`](exceptions.py.md), [`error_codes.py`](error_codes.py.md)
- `src/daytrade_it/interfaces/api/main.py:247-324` (API 예외 핸들러)
