# `src/daytrade_it/domain/entities/position.py`

> 기준 커밋 `a5f240c` · 154줄 · 계층: domain · 실매매 경로: 예

## 역할
보유 포지션 엔티티다(`position.py:12-154`). 수량 부호로 롱/숏을 표현하고 평균단가·평가손익을 계산한다.
실매매 경로에서는 `interfaces/mcp/tools.py:806-840`(`_risk_manager_positions_from_broker`)이 브로커 포지션을 이 타입으로 바꿔
`RiskManager.validate_trade` 의 노출 검사에 넘긴다(`domain/services/risk_manager.py:171,234,300-304`). ORM 변환은 `infrastructure/persistence/models.py:296`.
브로커 계층(`infrastructure/brokers/*`)의 `Position(...)` 은 별개 타입이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Position` | Entity | `ticker, quantity: Decimal(!=0), average_price(>0), current_price(>0)\|None, unrealized_pnl, opened_at` | `:24-29` |
| `quantity_must_not_be_zero` | field_validator | — | `Field(ne=0)` 대체(`:31-41`) |
| `compute_unrealized_pnl` | model_validator | — | 현재가 있고 손익 없으면 계산(`:43-50`) |
| `is_long` / `is_short` / `market_value` / `cost_basis` / `return_pct` | property | — | `:62-92` |
| `update_price` | 메서드 | `(price)` | 현재가·평가손익 갱신(`:94-99`) |
| `add_to_position` | 메서드 | `(quantity, price)` | 같은 방향 추가, 평균단가 재계산(`:101-123`) |
| `reduce_position` | 메서드 | `(quantity) -> Decimal` | 축소, 실현손익 반환(`:125-154`) |

## 데이터 흐름
- **입력**: `tools.py:830-836`(수량 0·평단 0 이하 건 제외, `current_price=p.current_price`, `opened_at=now_kst()`), ORM.
- **처리**: 필드 검증 → `compute_unrealized_pnl`. `risk_manager.py:171` 이 `market_value`(`:72-77`)를 합산한다.
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`, `value_objects.Ticker`.

## 상태·동시성
가변 엔티티. `validate_assignment=True`(`entities/base.py:22`) 때문에 필드 할당마다 필드·모델 검증이 다시 돈다.

## 에러 처리
`quantity == 0` 이면 `ValueError`(`:39-40`). `add_to_position` 은 0·반대 방향을 거부(`:103-108`), `reduce_position` 은 0 이하·초과 수량을 거부(`:127-132`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:141-151` | 전량 청산(`quantity == abs(self.quantity)`)이 불가능하다. `self.quantity -= quantity` 가 0 을 할당하면 `validate_assignment` 로 `quantity_must_not_be_zero`(`:39-40`)가 다시 돌아 `ValidationError` 가 난다. `:147-151` 의 `quantity != 0` / else 분기는 도달 불가다. 현재 `src`·`scripts` 에 호출자가 없어(검색 0건) 실영향은 없다. | 전량 청산은 별도 메서드로 "닫힌 포지션"을 반환하거나, 수량 0 을 허용하는 닫힘 상태를 둔다. 전량 청산 테스트를 추가한다. |
| 2 | Medium | `:134-138` | 실현손익을 체결가가 아니라 마지막 `current_price` 로 계산한다. `current_price` 가 없으면 조용히 0 을 돌려준다. | 체결가를 인자로 받고, 없으면 예외를 낸다. |
| 3 | Low | `:72-77`, `risk_manager.py:171` | `current_price` 가 None 이면 `market_value` 가 None 이고 노출 합산에서 0 으로 취급된다. 브로커가 현재가를 못 준 포지션은 노출에서 빠진다(risk_manager 문서 #2 참고). | 현재가가 없으면 `cost_basis` 로 대체한다. |
| 4 | Low | `:43-50` | `model_validator` 안에서 `object.__setattr__` 로 검증을 우회해 값을 쓴다. `validate_assignment` 와 섞여 할당 순서에 따라 결과가 달라질 수 있다(예: `update_price` 는 `:96` 할당 직후 검증기가 한 번, `:98` 에서 다시 계산). | 파생값은 `@computed_field` property 로 바꾼다. |

## 테스트
`tests/unit/domain/test_entities.py:158-181`(생성, 손익 계산 2건). `add_to_position`, `reduce_position`(특히 전량 청산), 숏 손익, `return_pct` 미검증.

## 관련
- [base.py](base.py.md), [../services/risk_manager.py](../services/risk_manager.py.md)
- [../../../../../../src/daytrade_it/interfaces/mcp/tools.py](../../../../../../src/daytrade_it/interfaces/mcp/tools.py)
