# `src/daytrade_it/infrastructure/brokers/base.py`

> 기준 커밋 `a5f240c` · 490줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
브로커 추상 인터페이스 `BrokerInterface` 와 주문·포지션·계좌·시세·분봉 데이터클래스를 정의한다(`base.py:1-5`). 모든 브로커 구현(`kiwoom_broker.py`, `core_paper_broker.py`, `sim_broker.py`, 레거시 `paper_broker.py`)과 `AutoTrader`·MCP 도구가 이 계약을 공유한다. 미국 시스템 gpt-quant-v2 에서 온 구조(Alpaca/IBKR 언급, `:370`)에 KRW·KST 기본값과 KRX 호가단위 메모를 덧댄 형태다. `KST`·`now_kst` 는 krx-quant-core 에서 받아 재수출한다(`:15-21`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `KST`, `now_kst` | 재수출 | `krx_quant_core.market.session` | KRX 시간대·현재시각(`:21`) |
| `OrderType` | StrEnum | `MARKET`, `LIMIT` | `:39-43` |
| `OrderSide` | StrEnum | `BUY`, `SELL` | `:46-50` |
| `OrderStatusEnum` | StrEnum | `PENDING…EXPIRED` 7개 | `:53-62` |
| `Account` | dataclass | `account_id, cash, buying_power, equity, currency="KRW", created_at=now_kst()` | 숫자 필드를 Decimal 로 강제(`:65-93`) |
| `Position` | dataclass | `ticker, quantity, average_price, current_price=None, …, side=""` | `side`·`market_value`·`unrealized_pnl` 파생(`:96-138`) |
| `Order` | dataclass | `ticker, quantity, side, order_type=MARKET, limit_price=None, client_order_id, time_in_force="day", lot_size=1, tick_size=None` | LIMIT 에 가격 필수, 수량>0, lot>0 검증(`:141-189`) |
| `OrderResult` | dataclass | `order_id, …, status, filled_avg_price, submitted_at, filled_at, message` | `is_filled`, `is_active`(`:192-249`) |
| `OrderStatus` | dataclass | `order_id, status, filled_quantity, remaining_quantity, filled_avg_price, updated_at` | `:252-279` |
| `MinuteBar` | frozen dataclass | `ts(naive KST), open, high, low, close, volume` | `:282-291` |
| `Quote` | dataclass | `ticker, bid, ask, …, last_price, volume, timestamp, lot_size, tick_size` | `mid_price`(한쪽 호가 비면 다른 쪽), `spread`, `spread_pct`(`:294-363`) |
| `BrokerInterface` | ABC | `connect, disconnect, get_account, get_positions, place_order, cancel_order, get_order_status, get_quote, is_connected`(추상), `get_minute_bars`(기본 `NotImplementedError`) | `:366-490` |

## 데이터 흐름
- **입력**: 데이터클래스 생성자 인자. 생성처: `kiwoom_broker.py:462,481,502,540,566,390`, `core_paper_broker.py:168,175,208,239`, `sim_broker.py:202,212,235,282,306`, `auto_trader.py:832-840,981-989`, `interfaces/mcp/tools.py:938,1116-1129`.
- **처리**: `__post_init__` 에서 숫자형을 `Decimal(str(x))` 로 변환하고(`:86-93,120-129,176-189,226-235,272-279,328-337`) `Position` 파생값을 계산한다(`:131-138`). `Quote.mid_price` 는 상·하한가 한쪽 호가 공백을 처리한다(`:339-350`).
- **출력/부작용**: 없음(순수 데이터·계약). 시각 기본값은 tz-aware KST(`:84,222,270,324`), `MinuteBar.ts` 만 naive KST(`:284`, CLAUDE.md 데이터 함정과 같은 관례).
- **외부 의존**: `krx_quant_core.market.session`(`:21`).
- **임포트하는 곳**: `application/trading/auto_trader.py:78`, `application/signals/entry_filter.py:44`, `application/signals/news_entry.py:19`, `application/replay/day_replay.py:40`, `interfaces/mcp/tools.py:420,822,938,1116`, `scripts/news_signal_poller.py:86`, `scripts/eval/replay_parity.py:81`, `scripts/eval/build_replay_events.py:46`, 같은 패키지 브로커 4종.

## 상태·동시성
데이터클래스는 가변(`frozen` 은 `MinuteBar` 만, `:282`)이다. `paper_broker.py` 는 저장한 `Position` 객체를 그대로 반환하고 나중에 고친다(`paper_broker.py:161-168`) — 공유 가변 객체다. 락·캐시 없음.

## 에러 처리
`Order.__post_init__` 이 `ValueError` 를 던진다(LIMIT 가격 누락, 수량≤0, lot≤0, `:184-189`). 인터페이스 docstring 은 실패 시 `BrokerError` 를 던진다고 적지만(`:397-399,410-411,424-426,438-440,454-456,469-471`) 강제하지 않는다. 구현마다 다르다: `KiwoomBroker.cancel_order` 는 실패를 False 로 돌려주고, 레거시 `PaperBroker` 는 `ValueError`/`RuntimeError` 를 던진다(`paper_broker.py:279,303,360`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `base.py:169` | `Order.order_type` 기본값이 `MARKET` 이다. 키움 시장가 코드는 미검증이고(`kiwoom_broker.py:65-67`), 어댑터는 MARKET 을 막지 않는다(`kiwoom_broker.py:410-412`). 현재 호출자는 모두 LIMIT 을 명시한다. | 기본값을 없애거나 `LIMIT` 으로 바꿔 호출자가 고르게 한다. |
| 2 | Low | `base.py:23-36` | `__all__` 에 `MinuteBar` 가 빠졌다. 실제로는 `kiwoom_broker.py:95`, `core_paper_broker.py:93`, `sim_broker.py:39`, `scripts/eval/replay_parity.py:81` 이 임포트한다. | `__all__` 에 추가한다. |
| 3 | Low | `base.py:132-133` | `quantity == 0` 인 `Position` 의 `side` 가 `"short"` 가 된다. | `quantity >= 0` 이면 `"long"`, 또는 0 이면 `"flat"`. |
| 4 | Low | `base.py:120-138` | `Position` 은 인자로 받은 `market_value`/`unrealized_pnl` 을 Decimal 로 바꾸지 않는다(다른 숫자 필드는 바꾼다). | 같은 변환을 추가한다. |
| 5 | Low | `base.py:352-363` | 한쪽 호가가 0 일 때 `spread`(`ask - bid`)는 음수나 가격 전체가 되고 `spread_pct` 도 의미를 잃는다. `mid_price` 만 이 경우를 처리한다. 이 파일 범위 밖 호출자는 확인하지 않았다(미확인). | 한쪽이 비면 `spread` 를 None 또는 0 으로 정의한다. |
| 6 | Low | `base.py:429-442` | `cancel_order` 계약은 "실패 시 `BrokerError`"인데 `KiwoomBroker` 는 False 를 돌려준다(`kiwoom_broker.py:310-331`). 호출자는 둘 다 처리한다(`auto_trader.py:861-868`). | docstring 을 "False 또는 BrokerError"로 맞춘다. |
| 7 | Low | `application/handlers/trade_execution.py:24` | (호출자 쪽) `TYPE_CHECKING` 아래에서 이 모듈에 없는 `BaseBroker` 를 임포트한다. 런타임 영향은 없고 타입검사만 깨진다(`application` 은 mypy `ignore_errors`). | `BrokerInterface` 로 고친다. |

## 테스트
`tests/unit/infrastructure/test_broker_base.py` — KRW 기본 통화, KST aware 기본 시각(Account/Quote/OrderResult/OrderStatus), Order·Quote lot/tick 기본값·Decimal 변환, lot≤0 거부, `KST == Asia/Seoul`, `mid_price` 양측·상한가·하한가·빈 호가.
비어 있는 시나리오: `Position` 파생값(side/market_value/pnl), `spread`/`spread_pct`, `OrderResult.is_active`, `Order` LIMIT 가격 누락·수량 0 거부.

## 관련
- `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`, `core_paper_broker.py`, `sim_broker.py`, `paper_broker.py`
- `src/daytrade_it/domain/services/tick_size.py`
- `docs/adr/005-abstract-broker.md`
