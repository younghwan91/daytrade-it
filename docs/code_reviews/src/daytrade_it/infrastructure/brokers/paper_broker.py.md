# `src/daytrade_it/infrastructure/brokers/paper_broker.py`

> 기준 커밋 `a5f240c` · 506줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
gpt-quant-v2 에서 온 레거시 종이 브로커다. 가격 캐시(`set_price`)로 즉시 체결을 흉내 내고 `KoreanCostModel` 로 슬리피지·수수료·거래세를 붙인다(`paper_broker.py:1-5,81-100`). docstring 예시는 미국 종목 `AAPL`·초기현금 100,000 이다(`:58,96`). 현재 데몬의 `--paper` 는 이 클래스가 아니라 `core_paper_broker.CorePaperBroker` 를 쓴다(`scripts/news_signal_poller.py:726-742`). 생성처는 `factory._create_paper_broker`(`factory.py:129`, 런타임 미사용)와 테스트뿐이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `PaperBrokerConfig` | dataclass | `initial_cash=100000, cost_model_config=CostModelConfig(), market=KOSPI, simulate_partial_fills=False, fill_probability=0.95` | `:36-69`. `simulate_partial_fills` 는 어디서도 읽지 않는다 |
| `PaperBroker` | class | `__init__(config=None, settings=None)` | `:81-128` |
| `connect`/`disconnect`/`is_connected` | method | 항상 성공 | `:130-142` |
| `get_account` | method | `() -> Account` | equity=현금+보유 시가(`:144-154`) |
| `get_positions` | method | `() -> list[Position]` | 캐시 가격으로 평가 갱신(`:156-169`) |
| `place_order` | method | `(Order) -> OrderResult` | 즉시 체결 또는 SUBMITTED 저장(`:171-257`) |
| `cancel_order` | method | `(order_id) -> bool` | `:259-272` |
| `get_order_status` | method | `(order_id) -> OrderStatus` | 없으면 `ValueError`(`:274-290`) |
| `get_quote` | method | `(ticker) -> Quote` | 캐시가 ±0.015% 스프레드(`:292-316`) |
| `set_price` | method | `(ticker, price)` | 테스트용 가격 주입(`:318-336`) |
| `get_order_history`, `reset` | method | — | `:338-355` |

## 데이터 흐름
- **입력**: `set_price` 로 넣은 가격, `Order`. 호출자: `factory.py:129`, `tests/unit/infrastructure/test_paper_broker.py:6`.
- **처리**: `place_order` → `get_quote`(캐시 없으면 `ValueError` → LIMIT 은 limit 가격 사용, 아니면 거부, `:179-189`) → LIMIT 은 `_check_limit_fill`(가격 조건 + `random.random() < fill_probability`, `:370-390`) → `KoreanCostModel.cost_of_trade`(`:215-221`) → 매수 현금 확인(`:227-230`) → `_execute_fill`(`:392-485`, 롱/숏 평균가 갱신).
- **출력/부작용**: 인스턴스 메모리 상태(현금·포지션·주문·이력·가격 캐시)만 바꾼다.
- **외부 의존**: `domain.services.cost_model`(krx-quant-core 재수출), `random`, `uuid`.

## 상태·동시성
가변 상태: `_cash`, `_positions`, `_orders`, `_order_history`, `_price_cache`(`:119-128`). 락 없음. 반환한 `Position` 객체를 내부에서 계속 수정한다(`:161-168`, `:332-336`).

## 에러 처리
미접속 시 `RuntimeError`(`:357-360`), 가격 없음·주문 없음은 `ValueError`(`:279,303`). 거부는 예외 대신 `status=REJECTED` 결과로 돌려준다(`:487-506`). 인터페이스 docstring 의 `BrokerError` 계약(`base.py:397-471`)과 다르다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `paper_broker.py:192-208,318-336` | 즉시 체결되지 않은 LIMIT 은 SUBMITTED 로 저장된 뒤 다시 평가되지 않는다. `set_price` 도 대기 주문을 체결시키지 않는다. 대기 주문은 영원히 미체결이다. | 레거시로 두면 docstring 에 명시하고, 쓰려면 `CorePaperBroker` 로 대체한다. |
| 2 | Low | `paper_broker.py:209,215-221` | LIMIT 체결가는 시장가이고, 그 위에 비용 모델 슬리피지가 붙는다. 그래서 매수 체결가가 limit 를 넘을 수 있다(`KoreanCostModel.cost_of_trade` 가 `apply_slippage` 를 적용, core `costs/model.py:184`). 체결가도 호가단위로 맞추지 않는다. | LIMIT 체결가를 `min(limit, fill)` 로 묶는다. |
| 3 | Low | `paper_broker.py:387` | `random.random()` 을 시드 없이 써서 결과가 재현되지 않는다. | `random.Random(seed)` 를 주입한다. |
| 4 | Low | `paper_broker.py:279,303,360` | `ValueError`/`RuntimeError` 를 던져 다른 구현(`BrokerError`)과 예외 계약이 다르다. | `BrokerError` 로 통일한다. |
| 5 | Low | `paper_broker.py:187-189,228-230` | 거부 결과를 `_orders` 에 저장하지 않아 그 `order_id` 로 상태를 조회하면 `ValueError` 다. | 거부도 저장한다. |
| 6 | Low | `paper_broker.py:444-478` | 보유 없이 매도하면 숏 포지션을 만든다. KRX 개인 계좌는 롱 전용이다(`interfaces/mcp/tools.py:1117-1120` 주석). | 보유 초과 매도를 거부한다. |
| 7 | Low | `paper_broker.py:54,61` | `simulate_partial_fills` 설정이 어디서도 쓰이지 않는다. | 삭제한다. |

## 테스트
`tests/unit/infrastructure/test_paper_broker.py` — 계좌 통화 KRW, 체결 시각 KST aware(2건).
비어 있는 시나리오: 체결 가격·비용, LIMIT 대기, 취소, 숏, 현금 부족 거부.

## 관련
- `src/daytrade_it/infrastructure/brokers/core_paper_broker.py`(현행 종이 브로커)
- `src/daytrade_it/infrastructure/brokers/factory.py`, `base.py`
- `src/daytrade_it/domain/services/cost_model.py`
