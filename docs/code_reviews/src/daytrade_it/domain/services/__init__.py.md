# `src/daytrade_it/domain/services/__init__.py`

> 기준 커밋 `a5f240c` · 46줄 · 계층: domain · 실매매 경로: 예(import 시점)

## 역할
도메인 서비스 패키지의 재수출 파사드다(`__init__.py:3-46`). 위험 게이트(코어 재수출), 위험 관리자, 신호 생성기, 호가 단위, 전략 헬퍼의 공개 이름을 모은다.
`cost_model`·`krx_session` 은 여기서 재수출하지 않는다 — 호출자는 하위 모듈을 직접 import 한다(예: `infrastructure/brokers/paper_broker.py`, `infrastructure/external/quant_airflow_db_client.py:40`).
Python 은 하위 모듈 import 전에 패키지 `__init__` 를 실행하므로, 라이브 데몬이 `domain.services.signal_generator`(`scripts/news_signal_poller.py:84`)나
`domain.services.risk_manager`(`application/trading/auto_trader.py:77`)를 import 할 때 이 파일이 실행되어 `trading_strategy` 등 미사용 모듈까지 로드한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DisclosureSeverity`, `GateAction`, `RiskGate`, `RiskGateConfig`, `RiskGateDecision`, `classify_disclosure_severity` | 재수출 | — | `risk_gate.py`(→ krx-quant-core) |
| `Account`, `RiskConfig`, `RiskManager`, `ValidationResult`, `ValidationStatus` | 재수출 | — | `risk_manager.py` |
| `SignalConfig`, `SignalGenerator` | 재수출 | — | `signal_generator.py` |
| `KRX_LOT_SIZE`, `round_to_tick`, `tick_size_for` | 재수출 | — | `tick_size.py` |
| `NewsBasedStrategy`, `StrategyConfig` | 재수출 | — | `trading_strategy.py` |

## 데이터 흐름
- **입력**: 없음.
- **처리**: 하위 모듈 5개를 import(`:3-20`). `risk_gate`·`tick_size` 를 거쳐 `krx_quant_core` 가 로드된다.
- **출력/부작용**: 없음.
- **외부 의존**: `krx-quant-core==0.7.0`(`pyproject.toml:48`), `kiwoom_client`(간접, `tick_size.py:3-5`).

## 상태·동시성
없음.

## 에러 처리
없음. 하위 모듈 하나라도 import 에 실패하면 서비스 패키지 전체를 못 쓴다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:20` | 런타임 호출자가 없는 `trading_strategy`(trading_strategy 문서 참고)를 라이브 import 경로에 끌어들인다. | 미사용 모듈을 재수출에서 빼거나 제거한다. |
| 2 | Low | `:3-20` | `cost_model`·`krx_session` 이 빠져 재수출 목록이 불완전하다. 일관성 문제일 뿐 동작 영향은 없다. | 둘 중 하나로 통일한다(전부 재수출 또는 `__init__` 비우기). |

## 테스트
패키지 루트를 직접 검증하는 테스트는 없다. `tests/unit/domain/test_*.py` 가 하위 모듈 import 로 간접 실행한다.

## 관련
- [risk_gate.py](risk_gate.py.md), [risk_manager.py](risk_manager.py.md), [signal_generator.py](signal_generator.py.md), [tick_size.py](tick_size.py.md), [trading_strategy.py](trading_strategy.py.md)
