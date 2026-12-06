# `src/daytrade_it/shared/errors/exceptions.py`

> 기준 커밋 `a5f240c` · 564줄 · 계층: shared · 실매매 경로: 간접

## 역할
프로젝트 공통 예외 계층이다. 기본 `GptQuantError` 가 오류 코드·메시지·details·UTC 타임스탬프·correlation_id 를 담고 `to_dict()` 로 직렬화한다(`exceptions.py:9-65`). 하위 클래스는 대역별 기본 코드(`error_codes`)와 도메인별 details 키를 채운다. 키움 브로커(`kiwoom_broker.py:106`), 종이 브로커(`core_paper_broker.py:59`), Toss/DART/Anthropic 클라이언트, 진입 필터(`application/signals/entry_filter.py:50`), API 예외 핸들러(`interfaces/api/main.py:20-26`)가 쓴다. Polygon·OpenAI·Tiingo 예외는 gpt-quant-v2 유래 레거시 벤더용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `GptQuantError` | exception | `(message, error_code=None, details=None, correlation_id=None)` (`:9-65`) | 기본 코드 `GPTQ-000`, `to_dict()`, `__str__` |
| `ConfigurationError` | exception | 기본과 동일 (`:73-90`) | GPTQ-100 |
| `ValidationError` | exception | `+ field=None, value=None` (`:98-123`) | GPTQ-200, details 에 field/value |
| `DomainError` | exception | 기본과 동일 (`:131-148`) | GPTQ-300 |
| `InsufficientFundsError` | exception | `(message=…, required_amount, available_amount, details, correlation_id)` (`:151-174`) | GPTQ-301, 코드 고정 |
| `InvalidSignalError` | exception | `(message=…, signal_type, symbol, …)` (`:177-200`) | GPTQ-302, 코드 고정 |
| `RiskLimitExceededError` | exception | `(message=…, limit_type, current_value, limit_value, …)` (`:203-229`) | GPTQ-303, 코드 고정 |
| `InfrastructureError` | exception | `+ cause: Exception \| None` (`:237-260`) | GPTQ-400, details 에 cause 문자열, `__cause__` 설정 |
| `DatabaseError` | exception | `+ query`(200자 절단) (`:263-286`) | GPTQ-401 |
| `CacheError` | exception | `+ key` (`:289-312`) | GPTQ-410 |
| `ExternalAPIError` | exception | `+ status_code, response_body`(500자 절단) (`:320-344`) | GPTQ-500 |
| `PolygonAPIError` | exception | `+ endpoint` (`:347-372`) | GPTQ-501, 레거시 |
| `OpenAIAPIError` | exception | `+ model` (`:375-400`) | GPTQ-510, 레거시 |
| `TiingoAPIError` | exception | `+ endpoint` (`:403-428`) | GPTQ-520, 레거시 |
| `TossNewsAPIError` | exception | ExternalAPIError 와 동일 (`:431-452`) | GPTQ-530 |
| `DartAPIError` | exception | ExternalAPIError 와 동일 (`:455-476`) | GPTQ-540 |
| `BrokerError` | exception | `+ broker_name` (`:484-505`) | GPTQ-600 |
| `OrderRejectedError` | exception | `(message=…, details, correlation_id, broker_name, order_id, rejection_reason, symbol)` (`:508-536`) | GPTQ-601, 코드 고정 |
| `InsufficientMarginError` | exception | `(…, required_margin, available_margin)` (`:539-564`) | GPTQ-602, 코드 고정 |

## 데이터 흐름
- **입력**: 직접 임포트 — `infrastructure/external/dart_client.py:31`, `toss_news_client.py:43`, `anthropic_client.py:42`, `news_poller.py:29`, `quant_airflow_db_client.py:43`, `tiingo_client.py:20`, `polygon_client.py:42`, `infrastructure/brokers/sim_broker.py:48`, `application/signals/entry_filter.py:50`, `interfaces/api/main.py:20`, `scripts/eval/build_replay_events.py:51`. 패키지 경유 — `kiwoom_broker.py:106`, `core_paper_broker.py:59`, `openai_client.py:26`.
- **처리**: 생성자에서 details dict 를 채우고(`:33`), `datetime.now(UTC)` 를 찍는다(`:34`). `InfrastructureError` 는 `cause` 를 문자열로 details 에 넣고 `__cause__` 로 체인한다(`:250-260`).
- **출력/부작용**: `to_dict()`(`:37-46`)는 `interfaces/api/main.py:247-324` 의 핸들러가 HTTP 400/422/503/502 응답 본문에 쓴다(main.py 에서 확인한 상태 코드 위치 `:258`, `:276`, `:300`, `:324`).
- **외부 의존**: `error_codes` 만.

## 상태·동시성
예외 인스턴스 상태뿐. 클래스 속성 `error_code` 를 생성자에서 인스턴스 속성으로 덮는다(`:31-32`).

## 에러 처리
해당 없음(예외 정의 모듈).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:113-117`, `:164-168`, `:190-194`, `:217-223`, `:250-253`, `:277-279`, `:303-305`, `:334-338`, `:362-364`, `:390-392`, `:418-420`, `:497-499`, `:523-529`, `:553-557` | `details = details or {}` 뒤 키를 넣으므로, 호출자가 비어 있지 않은 dict 를 넘기면 그 dict 를 제자리 수정한다. 같은 dict 를 여러 예외에 재사용하면 키가 섞인다. | `details = dict(details or {})`. |
| 2 | Low | `:115-117`, `:37-46` | `ValidationError(value=…)` 는 임의 객체를 details 에 넣고 `to_dict()` 는 그대로 반환한다. JSON 직렬화 불가 값이면 API 핸들러 응답 생성에서 실패한다(핸들러 직렬화 방식 미확인). 입력값을 응답에 되돌려 주는 것도 노출 위험이다. | `repr()` 절단 저장. |
| 3 | Low | `:156-174`, `:182-200`, `:208-229`, `:513-536`, `:544-564` | 이 다섯 클래스는 `error_code` 인자를 받지 않아 세부 코드(예: `OPENAI_RATE_LIMIT` 식 구분)를 줄 수 없다. 다른 클래스와 시그니처가 다르다. | 필요해지면 `error_code` 인자 추가. |
| 4 | Low | `:9-17` | docstring 예시 코드 `"GPTQ-001"` 은 존재하지 않는 형식이다(기본은 `GPTQ-000`, `:20`). | 문구 정정. |

## 테스트
전용 테스트 없음. 하위 클래스는 `tests/unit/infrastructure/test_toss_news_client.py:24`(TossNewsAPIError), `test_sim_broker.py:10`(BrokerError) 등에서 간접 사용. `to_dict()`·`__str__`·details 병합 시나리오가 비어 있다.

## 관련
- [`error_codes.py`](error_codes.py.md), [`__init__.py`](__init__.py.md)
- `src/daytrade_it/interfaces/api/main.py:247-324`
- `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`
