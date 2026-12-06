# `scripts/eval/costs.py`

> 기준 커밋 `a5f240c` · 63줄 · 계층: scripts · 실매매 경로: 아니오

## 역할
연구 스크립트용 왕복 비용 함수다. 리터럴 비용(예전 `COST = 0.00215`, 스프레드 누락으로 15bp 이상 낙관)을 없애려고 krx-quant-core `round_trip_cost`(종이 브로커가 쓰는 같은 모델)에 위임하고, 코어가 모르는 스프레드만 실측값으로 넣는다(`:1-27`). CLAUDE.md "비용은 리터럴로 쓰지 않는다"가 가리키는 정본이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MEASURED_SPREAD` | 상수 | `dict[(시장, at_open), float]` | 왕복 스프레드: 거래소 17.2/14.0bp, 코스닥 30.9/19.2bp (`:44-49`) |
| `round_trip` | 함수 | `(on: date\|str, market: str, *, at_open=False) -> float` | 왕복 비용률(소수) (`:54-63`) |

## 데이터 흐름
- **입력**: `scripts/eval/rr_entry_filter.py:36`, `scripts/eval/volume_entry.py:27` 이 import(`sys.path` 에 `scripts/eval` 을 두는 방식). `market` 은 kr_quant 종목 마스터의 한글 시장명("거래소"/"코스닥").
- **처리**: 날짜 파싱 → `(market, at_open)` 스프레드, 없으면 거래소 값 → `round_trip_cost(day, Market, slippage_one_way=spread/2)`(`:61-63`).
- **출력/부작용**: float. 부작용 없음.
- **외부 의존**: `krx_quant_core.costs.model.round_trip_cost`, `krx_quant_core.market.codes.Market`.

## 상태·동시성
없음.

## 에러 처리
날짜 문자열 형식 오류는 `ValueError`. 그 밖엔 코어에 맡긴다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `costs.py:62-63` | 모르는 시장명(코넥스, None, 영문 "KOSDAQ" 등)은 조용히 가장 싼 거래소 스프레드·KOSPI 세율로 계산한다. 호출자가 다른 표기를 넘기면 비용이 낮게 잡힌다. CLAUDE.md "비용은 정가로" 취지와 반대 방향의 기본값이다. | 모르는 시장명은 예외를 내거나 가장 비싼 값(코스닥)을 쓴다. |
| 2 | Low | `costs.py:24-27`; `src/daytrade_it/application/research/forward_gate.py:31` | 이 모듈이 내는 왕복 비용(37~54bp)과 전진 게이트의 고정 36.7bp 가 다르다. 게이트 값은 사전등록으로 고정됐다(그 파일 리뷰 참조). 두 숫자가 레포에 공존한다는 사실만 기록한다. | 게이트 보고서에 이 함수 기준 값을 보조로 적는다. |

## 테스트
`tests/unit/scripts/test_autoresearch_guards.py` 가 `MEASURED_SPREAD` 를 import 해 다른 스크립트의 비용 계산과 대조한다(`:491-493`). `round_trip` 자체의 단위 테스트(시장별 값, 알 수 없는 시장, 날짜 문자열)는 없다.

## 관련
- [`scripts/eval/rr_entry_filter.py`](../../../../scripts/eval/rr_entry_filter.py), [`scripts/eval/volume_entry.py`](../../../../scripts/eval/volume_entry.py)
- [`src/daytrade_it/application/research/forward_gate.py`](../../../../src/daytrade_it/application/research/forward_gate.py)
- `scripts/eval/edge_spread.py`(스프레드 측정, 문서에서 인용)
