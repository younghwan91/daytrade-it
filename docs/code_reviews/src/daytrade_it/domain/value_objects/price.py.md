# `src/daytrade_it/domain/value_objects/price.py`

> 기준 커밋 `a5f240c` · 135줄 · 계층: domain · 실매매 경로: 아니오

## 역할
양수·소수 둘째 자리까지의 금액과 통화(기본 USD) 값 객체다(`price.py:11-135`). `src` 에서 쓰는 곳은 미사용 `domain/services/trading_strategy.py:35,113` 뿐이다(검색 결과).
라이브 가격은 `Decimal`(브로커 `Quote`, 엔티티 필드)로 다룬다. gpt-quant-v2 유래 미사용 코드다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Price` | ValueObject | `value: Decimal(>0, 소수 2자리 이하), currency="USD"` | `:11-19` |
| `coerce_to_decimal` / `validate_price` / `validate_currency` | validator | — | `:21-54` |
| `add` / `subtract` / `multiply` | 메서드 | 같은 통화끼리, 결과 양수 | `:56-85` |
| 비교 연산자 | 메서드 | 통화 다르면 `ValueError` | `:101-131` |

## 데이터 흐름
- **입력**: 호출자 없음(`trading_strategy.should_exit` 인자 타입만).
- **처리**: `str(v)` 경유 `Decimal` 변환(`:28`) → 양수·자릿수 검사(`:35-43`).
- **출력/부작용**: 없음.
- **외부 의존**: `decimal`, `pydantic`.

## 상태·동시성
불변.

## 에러 처리
0 이하·소수 3자리 이상·잘못된 통화는 `ValueError`. `NaN`·`Infinity` 입력은 비교·`quantize` 에서 `decimal.InvalidOperation` 이 나는데, `ValueError` 가 아니라 pydantic 이 `ValidationError` 로 감싸지 않는다(미확인: pydantic 버전별 처리).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:19` | 기본 통화가 USD 다. KRX 시스템에서 이 타입을 쓰기 시작하면 KRW 금액이 USD 로 표시된다. | 기본값을 `KRW` 로 바꾸거나 기본값을 없앤다. |
| 2 | Low | `:21-29`, `:35-43` | `NaN`/`Infinity` 가 `ValidationError` 가 아닌 `InvalidOperation` 으로 새어 나간다. | `v.is_finite()` 검사를 먼저 한다. |
| 3 | Low | 파일 전체 | 런타임 호출자가 미사용 모듈 하나뿐이다. | 정리 대상. |

## 테스트
`tests/unit/domain/test_value_objects.py:73-89`(`TestPrice`). NaN·통화 불일치 비교 미검증.

## 관련
- [base.py](base.py.md), [../services/trading_strategy.py](../services/trading_strategy.py.md)
