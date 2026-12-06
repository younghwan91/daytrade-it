# `src/daytrade_it/domain/services/risk_manager.py`

> 기준 커밋 `a5f240c` · 372줄 · 계층: domain · 실매매 경로: 예

## 역할
진입 직전 주문을 위험 한도로 검증하는 도메인 서비스다(`risk_manager.py:82-363`). 위험 게이트(공시·감성, core 재수출) → 일일 손실 → 계좌 노출 → 매수 여력 → 손익비 → 종목 수량 순으로 검사한다.
라이브 경로: `AutoTrader` 가 진입마다 `RiskManager(RiskConfig(max_position_value=max_trader_exposure/10))` 를 만들어 `MCPToolContext` 에 넣고(`application/trading/auto_trader.py:566-573`),
`interfaces/mcp/tools.py:1028-1036`(`execute_trade`)이 `validate_trade` 를 부른 뒤 거절이면 `ValueError` 로 주문을 막는다. 청산(`close_position`, AutoTrader flatten)은 이 검사를 거치지 않는다(`tools.py:1085`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ValidationStatus` | StrEnum | `APPROVED, REJECTED, NEEDS_REVIEW` | `:13-18`(`NEEDS_REVIEW` 는 생성하는 곳 없음) |
| `ValidationResult` | frozen dataclass | `status, reason, details` | `:21-43` |
| `Account` | frozen dataclass | `balance, equity, buying_power, daily_pnl=0` | `:46-60` |
| `RiskConfig` | frozen dataclass | `max_position_value=50000, max_position_shares=1000, daily_loss_limit=-5000, max_total_exposure_pct=80.0, min_buying_power_pct=20.0` | `:63-79` |
| `RiskManager.validate_trade` | 메서드 | `(signal, account, current_positions=None, sentiment=None, disclosure_type=None) -> ValidationResult` | `:194-323` |
| `RiskManager.check_force_exit` | 메서드 | `(ticker, disclosure_type) -> RiskGateDecision` | 보유 종목 강제 청산 판정(`:325-363`) |
| `check_position_limit` / `check_daily_loss_limit` / `check_total_exposure` / `calculate_risk_reward` | 메서드 | — | 개별 검사(`:129-192`) |

## 데이터 흐름
- **입력**: `tools.py:1028-1034` — `signal`(COMPOSITE BUY), `Account`(브로커 계좌, `daily_pnl=0` 고정, `tools.py:798-803`), 브로커 포지션을 도메인 `Position` 으로 바꾼 목록(`tools.py:806-840`),
  `sentiment=None`, `disclosure_type`(DART DB 의 최근 1주 중대 공시, `tools.py:1011-1024`).
- **처리**: `risk_gate.evaluate`(`:235-250`) → `check_daily_loss_limit`(`:253`) → `check_total_exposure`(`:264`) → 매수 여력(`:273-282`) → `calculate_risk_reward`(`:285-297`) → `check_position_limit`(`:300-316`).
- **출력/부작용**: `ValidationResult`. 부작용 없음.
- **외부 의존**: `risk_gate.py`(krx-quant-core), `entities.Position`·`TradingSignal`, `value_objects.Sentiment`·`Ticker`.

## 상태·동시성
무상태(설정·게이트 참조만). AutoTrader 가 진입마다 새 인스턴스를 만든다.

## 에러 처리
예외를 던지지 않고 `ValidationResult` 로 거절한다. 게이트·하위 호출의 예외는 그대로 전파된다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:162-172`, `:264` | 계좌 노출 검사가 **이번 주문 금액을 더하지 않고** 기존 포지션 평가액만 본다. 노출이 한도(라이브 100만원, `auto_trader.py:152-155,571`) 바로 아래면 최대 40만원짜리 진입(`auto_trader.py:94`)이 통과해 한도를 넘는다. `auto_trader.py:99-100` 주석은 이 검사가 "~한도를 넘으면 새 진입을 거절" 한다고 기대한다. 또 브로커가 현재가를 못 준 포지션은 `market_value=None` → 0 으로 빠진다(`:171`). | `check_total_exposure(positions, new_notional)` 로 주문 금액(지정가 × 수량)을 더하고, 현재가가 없으면 `cost_basis` 로 대체한다. 경계 테스트를 추가한다. |
| 2 | Medium | `:285-297`, 생성 `signal_generator.py:127-128,289-307` | 손익비 검사가 라이브에서 항상 통과하는 상수 검사다. COMPOSITE 신호의 예측 수익·낙폭은 NEWS 신호의 `score×8`, `−score×4` 뿐이고(TECHNICAL 신호는 값이 없다, `application/signals/entry_filter.py:162-175`), 비율은 점수와 무관하게 2.0 ≥ 1.5 다. 검사가 실제 위험을 거른다는 인상을 주지만 아무것도 거르지 않는다. | 근거 없는 예측값 생성을 없애고(signal_generator 문서 #1), 이 검사는 실측 근거가 생길 때까지 제거하거나 "미평가" 로 표시한다. |
| 3 | Low | `:306-308` | 종목 수량 검사가 "assumes $100/share" 로 100주를 가정한다(미국 시스템 잔재). 라이브 주문은 1주이고(`tools.py:841-844` 주석) 가격도 반영하지 않아 사실상 항상 통과한다. | 실제 주문 수량과 지정가를 인자로 받는다. |
| 4 | Low | `:75-77`, `tools.py:787-791` | 기본 `daily_loss_limit=-5000` 은 USD 시절 값으로 KRW 에서는 5천원이다. 현재 `daily_pnl` 이 항상 0 이라 무력하지만, 일일 손익을 연결하는 순간 사실상 첫 손실에 진입이 멈춘다. `max_total_exposure_pct`·`max_position_value=50000` 도 USD 시절 값이다(`max_total_exposure_pct` 는 어디서도 읽지 않는다). | KRW 기준값으로 바꾸고 미사용 필드는 지운다. |
| 5 | Low | `:98-111` | 클래스 docstring 이 "실제 호출부 없음(not wired)" 이라고 적지만 지금은 `tools.py:1028` 에서 라이브로 호출된다. | docstring 을 현행화한다. |
| 6 | Low | `:188-190` | 낙폭이 0 이상이면 `inf` 를 돌려 손익비 검사를 무조건 통과시킨다. | 예측 낙폭이 없으면 검사를 건너뛰었다고 `details` 에 남긴다. |

## 테스트
`tests/unit/domain/test_risk_manager.py`(9건: 게이트 통합, 강제 청산). 노출 검사(신규 주문 포함 여부·현재가 없음), 매수 여력, 손익비, 수량 검사는 미검증이다.
간접: `tests/unit/interfaces/mcp/test_tools.py`, `tests/unit/application/trading/test_auto_trader.py`.

## 관련
- [risk_gate.py](risk_gate.py.md), [signal_generator.py](signal_generator.py.md), [../entities/position.py](../entities/position.py.md)
- [../../../../../../src/daytrade_it/interfaces/mcp/tools.py](../../../../../../src/daytrade_it/interfaces/mcp/tools.py)
- [../../../../../../src/daytrade_it/application/trading/auto_trader.py](../../../../../../src/daytrade_it/application/trading/auto_trader.py)
