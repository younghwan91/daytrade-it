# `src/daytrade_it/domain/value_objects/percentage.py`

> 기준 커밋 `a5f240c` · 106줄 · 계층: domain · 실매매 경로: 아니오

## 역할
퍼센트 값(50.0 = 50%) 값 객체와 소수·bp 변환이다(`percentage.py:9-106`). `value_objects/__init__.py:5,15` 재수출 외에 `src`·`scripts` 에서 쓰는 곳이 없다(검색 0건, 테스트만). gpt-quant-v2 유래 미사용 코드다.
연구 코드의 bp·비용 계산은 이 타입이 아니라 `scripts/eval/costs.py` 등 float 를 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Percentage` | ValueObject | `value: float`(범위 제한 없음) | `:9-16` |
| `as_decimal` / `as_basis_points` | property | `value/100`, `value×100` | `:18-26` |
| `of` | 메서드 | `(amount) -> float` | `:28-44` |
| 비교·`+`·`−`·`×` | 메서드 | `Percentage` 끼리, `×` 는 스칼라 | `:54-102` |

## 데이터 흐름
- **입력**: 호출자 없음.
- **처리**: 산술만.
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`.

## 상태·동시성
불변.

## 에러 처리
없음(검증기 없음).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:42-44` | `Decimal` 분기와 기본 분기가 같은 식이라 분기가 무의미하고, `Decimal` 입력을 float 로 바꿔 정밀도를 잃는다. | 분기를 지우거나 `Decimal` 이면 `Decimal` 로 계산한다. |
| 2 | Low | `:98-102` | `__rmul__` 이 없어 `2 * Percentage(...)` 는 `TypeError` 다. | `__rmul__ = __mul__`. |
| 3 | Low | 파일 전체 | 런타임 호출자 0건. | 정리 대상. |

## 테스트
`tests/unit/domain/test_value_objects.py:149-163`(`TestPercentage`).

## 관련
- [base.py](base.py.md)
