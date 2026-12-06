# `src/daytrade_it/domain/services/tick_size.py`

> 기준 커밋 `a5f240c` · 64줄 · 계층: domain · 실매매 경로: 예

## 역할
KRX 호가가격단위 규칙의 얇은 어댑터다(`tick_size.py:1-64`). 표는 `kiwoom_client.tick_size`, 시장 공통 헬퍼(`KRX_LOT_SIZE` 포함)는 `krx_quant_core.market.ticks` 에 있고,
이 파일은 `Exchange` 인자·`Decimal` 반환 API 를 유지할 뿐이다(의도된 구조). 라이브 경로: 키움 주문 가격 반올림 `infrastructure/brokers/kiwoom_broker.py:438`,
종이 장부 `infrastructure/brokers/core_paper_broker.py:152`.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `KRX_LOT_SIZE` | 재수출 상수 | — | 매매 단위 |
| `tick_size_for` | 함수 | `(price: Decimal, market: Exchange) -> Decimal` | 가격대별 최소 호가 단위(`:25-48`) |
| `round_to_tick` | 함수 | `(price: Decimal, market: Exchange) -> Decimal` | 호가 단위로 내림(`:51-64`) |

## 데이터 흐름
- **입력**: 주문 지정가(`Decimal`, KRW)와 시장(`Exchange`). 키움·종이 브로커는 항상 `Exchange.KOSPI` 를 넘긴다(`kiwoom_broker.py:438`, `core_paper_broker.py:152`).
- **처리**: `isinstance(market, Exchange)` 검사(`:44-45`, `:61-62`) → core 함수 위임(`:47`, `:63`).
- **출력/부작용**: `Decimal` 반환. 부작용 없음.
- **외부 의존**: `krx-quant-core==0.7.0`, `kiwoom_client`(간접), `entities.stock.Exchange`.

## 상태·동시성
없음.

## 에러 처리
`Exchange` 가 아니면 `ValueError`(`:45`, `:62`). 가격 양수 검사는 core 에 맡긴다(`round_to_tick` docstring 의 "Must be positive" 는 이 파일에서 검사하지 않는다).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:52`, `:59`, `kiwoom_broker.py:428-439` | 항상 내림이고, 키움 브로커는 매수·매도 구분 없이 이 함수를 쓴다. 매수 지정가가 틱 사이 값이면 내림으로 의도보다 낮아져 미체결 가능성이 커진다. 현재 라이브 진입은 `quote.ask`(이미 유효 틱)를 넘겨 값이 바뀌지 않고, 청산은 매수호가 아래 할인가를 내림해 더 공격적으로 체결되는 쪽이라 실영향은 작다. | 방향별 반올림 정책을 인자로 명시한다. |

얇은 어댑터이며 표 자체의 정확성은 core·kiwoom_client 범위다.

## 테스트
`tests/unit/domain/test_tick_size.py`(9건: 가격대 경계, 내림, 잘못된 시장).

## 관련
- [../entities/stock.py](../entities/stock.py.md), [cost_model.py](cost_model.py.md)
- [../../../../../../src/daytrade_it/infrastructure/brokers/kiwoom_broker.py](../../../../../../src/daytrade_it/infrastructure/brokers/kiwoom_broker.py)
