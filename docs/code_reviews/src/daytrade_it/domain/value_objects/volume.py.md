# `src/daytrade_it/domain/value_objects/volume.py`

> 기준 커밋 `a5f240c` · 84줄 · 계층: domain · 실매매 경로: 아니오

## 역할
음이 아닌 정수 거래량 값 객체다(`volume.py:10-84`). `value_objects/__init__.py:9,19` 재수출 외에 `src`·`scripts` 에서 쓰는 곳이 없다(검색 0건, 테스트만).
거래량은 실제로 DB 행(`daily_bars.volume`, `minute_bars`)의 정수로 다룬다. gpt-quant-v2 유래 미사용 코드다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Volume` | ValueObject | `value: int(>=0)` | `:10-25` |
| `+` / `−` | 메서드 | 결과 음수면 `ValueError` | `:27-40` |
| 비교 연산자 | 메서드 | `Volume` 끼리, `__eq__` 는 int 도 | `:50-80` |

## 데이터 흐름
- **입력**: 호출자 없음.
- **처리**: 음수 검사(`:23-24`).
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`.

## 상태·동시성
불변.

## 에러 처리
음수는 `ValueError` → `ValidationError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | 파일 전체 | 런타임 호출자 0건. | 정리 대상. |

그 밖의 결함은 발견 없음.

## 테스트
`tests/unit/domain/test_value_objects.py:90-107`(`TestVolume`).

## 관련
- [base.py](base.py.md)
