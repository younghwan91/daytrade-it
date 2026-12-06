# `src/daytrade_it/domain/services/risk_gate.py`

> 기준 커밋 `a5f240c` · 34줄 · 계층: domain · 실매매 경로: 예

## 역할
감성·DART 공시 기반 위험 게이트(진입 차단, 중대 공시 시 강제 청산)를 krx-quant-core 에서 재수출하는 얇은 모듈이다(`risk_gate.py:1-34`).
키워드 분류·거래정지 사유 판정·판정 순서는 `krx_quant_core.risk.disclosure` 에 있다(의도된 구조). 원본과의 유일한 차이는 `RiskGate.evaluate` 가
구조적 타입 `SentimentLike` 를 받는다는 점이다(`:9-11`). 라이브 경로: `domain/services/risk_manager.py:9,127,235-250` → `interfaces/mcp/tools.py:1028`(`execute_trade`) → `AutoTrader`.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DisclosureSeverity` | 재수출 | — | 공시 심각도 |
| `GateAction` | 재수출 | `PASS, REJECT, HALT_ENTRY, …` | 게이트 행동(core `risk/disclosure.py:134-146`) |
| `RiskGate`, `RiskGateConfig`, `RiskGateDecision` | 재수출 | — | 평가기·설정·결과 |
| `SentimentLike` | 재수출 Protocol | `score, confidence, is_bearish` | `value_objects.Sentiment` 가 구조적으로 만족 |
| `classify_disclosure_severity` | 재수출 함수 | — | 공시 제목 → 심각도 |

## 데이터 흐름
- **입력**: 없음(재수출).
- **처리**: `krx_quant_core.risk.disclosure` import(`:16-24`).
- **출력/부작용**: 없음.
- **외부 의존**: `krx-quant-core==0.7.0`.

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| — | — | — | 발견 없음. 얇은 재수출이며 로직은 core 에 있다(CLAUDE.md 의도). 게이트를 소비하는 쪽의 문제는 [risk_manager.py](risk_manager.py.md) 문서에 적었다. | — |

## 테스트
`tests/unit/domain/test_risk_gate.py`(32건: 공시 분류, 거래정지 사유, 공시·감성 주도 판정, 우선순위). `tests/unit/domain/test_risk_manager.py` 가 통합 경로를 검증한다.

## 관련
- [risk_manager.py](risk_manager.py.md), [../value_objects/sentiment.py](../value_objects/sentiment.py.md)
- [../../../../../../src/daytrade_it/interfaces/mcp/tools.py](../../../../../../src/daytrade_it/interfaces/mcp/tools.py)
