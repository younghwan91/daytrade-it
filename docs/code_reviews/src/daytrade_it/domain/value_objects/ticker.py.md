# `src/daytrade_it/domain/value_objects/ticker.py`

> 기준 커밋 `a5f240c` · 53줄 · 계층: domain · 실매매 경로: 예

## 역할
6자리 숫자 KRX 종목코드 값 객체다(`ticker.py:11-53`). 뉴스·공시 수집(`infrastructure/external/toss_news_client.py:85`, `dart_client.py:82`),
라이브 데몬(`scripts/news_signal_poller.py`), 진입 필터·신호(`application/signals/*`), 리플레이(`application/replay/*`), DB 클라이언트(`infrastructure/external/quant_airflow_db_client.py`)가 모두 이 타입으로 종목을 다룬다.
수집 클라이언트는 검증 실패 코드를 로그(debug)만 남기고 건너뛴다(`toss_news_client.py:84-91`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Ticker` | ValueObject | `value: str` | `:11-20` |
| `validate_ticker` | field_validator | `^\d{6}$` | `:22-33` |
| `__str__` / `__hash__` / `__eq__` / `__repr__` | 메서드 | 값 기반. 문자열과도 비교(`other.upper()`) | `:35-53` |

## 데이터 흐름
- **입력**: 외부 소스의 종목코드 문자열.
- **처리**: 빈 값 거부(`:26-27`) → 정규식 검사(`:30-31`).
- **출력/부작용**: 없음.
- **외부 의존**: `re`, `pydantic`.

## 상태·동시성
불변.

## 에러 처리
빈 값·형식 위반 시 `ValueError` → `ValidationError`(`:27`, `:31`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:30` | `re.match(r"^\d{6}$", v)` 는 (a) `$` 가 끝의 개행 앞에서도 맞아 `"005930\n"` 을 통과시키고, (b) `\d` 가 유니코드 숫자(전각 `００５９３０` 등)도 받는다. 통과한 값은 `"005930"` 과 다른 값이라 DB 조회·중복 제거가 조용히 어긋난다. | `re.fullmatch(r"[0-9]{6}", v)` 로 바꾸고 회귀 테스트를 추가한다. |
| 2 | Low | `:30` | 영문자가 섞인 6자리 단축코드(일부 신규 상장 ETF 등)를 거부한다(미확인: 매매 대상 보통주에 그런 코드가 있는지). 수집 클라이언트가 debug 로그로만 버리므로(`toss_news_client.py:84-91`) 누락이 눈에 띄지 않는다. `__eq__` 의 `other.upper()`(`:48`)는 영문 코드를 염두에 둔 흔적이지만 검증이 막는다. | 대상 유니버스에 영문 코드가 있는지 종목 마스터로 확인하고, 있으면 `[0-9A-Z]{6}` 으로 넓힌다. 버린 코드 수를 info 로그로 남긴다. |

## 테스트
`tests/unit/domain/test_value_objects.py:19-72`(`TestTicker`: 형식, 빈 값, 비교, 해시). 개행 포함·유니코드 숫자 입력 미검증.

## 관련
- [base.py](base.py.md), [../entities/news.py](../entities/news.py.md), [../entities/signal.py](../entities/signal.py.md)
- [../../../../../../src/daytrade_it/infrastructure/external/toss_news_client.py](../../../../../../src/daytrade_it/infrastructure/external/toss_news_client.py)
