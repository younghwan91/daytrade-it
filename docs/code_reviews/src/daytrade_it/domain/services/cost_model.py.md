# `src/daytrade_it/domain/services/cost_model.py`

> 기준 커밋 `a5f240c` · 46줄 · 계층: domain · 실매매 경로: 간접

## 역할
krx-quant-core 의 한국 주식 거래비용 모델(거래세 + 위탁수수료 + 슬리피지, 호가 반올림 체결)을 그대로 재수출하는 얇은 모듈이다(`cost_model.py:1-46`).
로직은 `krx_quant_core.costs.model` 에 있다(의도된 구조, CLAUDE.md "실매매 안전"). 이 레포의 기존 import 경로를 유지하는 것이 유일한 목적이다.
호출자: `infrastructure/brokers/paper_broker.py:116`(종이 브로커), `infrastructure/brokers/factory.py:126`, `application/handlers/backtest.py:167`, `scripts/demo_cost_wall.py:17`.
연구 스크립트의 비용은 별도 정문 `scripts/eval/costs.py`(core `round_trip_cost` 위임)를 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DEFAULT_COMMISSION_RATE`, `DEFAULT_KOSDAQ_SLIPPAGE_PCT`, `DEFAULT_KOSDAQ_TAX_RATE`, `DEFAULT_KOSPI_SLIPPAGE_PCT`, `DEFAULT_KOSPI_TAX_RATE` | 재수출 상수 | — | core 기본 요율 |
| `CostModelConfig` | 재수출 | — | 요율 설정 |
| `KoreanCostModel` | 재수출 | — | 비용 계산기 |
| `TradeCost` | 재수출 | — | 비용 내역 |

## 데이터 흐름
- **입력**: 없음(재수출).
- **처리**: `krx_quant_core.costs.model` import(`:26-35`).
- **출력/부작용**: 없음.
- **외부 의존**: `krx-quant-core==0.7.0`(`pyproject.toml:48`).

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:15-17` | docstring 이 "기본 `CostModelConfig` 세율은 명시적 0.20%" 라고 적는다. 그 값은 core 0.7.0 에 있고 이 파일은 확인할 수 없다. core 핀을 올릴 때 이 설명이 낡을 수 있다(미확인: 현재 core 기본값). | 수치를 docstring 에서 빼고 core 문서로 링크한다. |

얇은 재수출이므로 로직 결함은 이 파일 범위 밖이다.

## 테스트
`tests/unit/domain/test_cost_model.py`(16건: 거래세, 수수료, 슬리피지, 매매 비용, 설정 덮어쓰기). 재수출 경로로 core 동작을 검증한다.

## 관련
- [../../../../../../scripts/eval/costs.py](../../../../../../scripts/eval/costs.py) — 연구용 비용 정문
- [tick_size.py](tick_size.py.md), [risk_gate.py](risk_gate.py.md)
