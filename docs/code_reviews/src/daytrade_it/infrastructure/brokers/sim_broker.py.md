# `src/daytrade_it/infrastructure/brokers/sim_broker.py`

> 기준 커밋 `a5f240c` · 319줄 · 계층: infrastructure · 실매매 경로: 아니오(리플레이 전용)

## 역할
과거 하루의 분봉으로 실매매 `AutoTrader` 를 재생할 때 쓰는 브로커다(`sim_broker.py:1-22`). 분 m 의 호가는 그 분봉 시가(ask)와 1틱 아래(bid)다. 시장성 지정가는 즉시, 대기 지정가는 이후 완료된 봉이 가격을 관통할 때 체결한다. 현재 분 이후 정보가 새지 않도록 모든 공개 호출이 먼저 완료 봉으로 정산하고, `get_minute_bars` 는 현재 분을 숨긴다. CLAUDE.md "채택 전엔 실매매 코드를 그대로 돌리는 리플레이(`application/replay`, `scripts/eval/replay_parity.py`)로 확인한다"의 브로커 쪽 구현이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SimBroker` | class | `__init__(bars, prev_close, clock, cash=1_100_000, limit_base=None)` | `:51-76` |
| `fills`, `rejections` | 속성 | `list[dict]` | 체결·자금부족 취소 기록(`:74-76`) |
| `has_bars` | method | `(ticker) -> bool` | `:181-182` |
| `connect`/`disconnect`/`is_connected` | method | 항상 연결 | `:186-194` |
| `get_account` | method | `() -> Account` | cash=시작 예수금, buying_power=실잔액, equity=잔액+평가(`:196-207`) |
| `get_positions` | method | `() -> list[Position]` | 현재 분 시가(없으면 직전 종가)로 평가(`:209-220`) |
| `get_quote` | method | `(ticker) -> Quote` | 시가/1틱 스프레드, 상·하한가 시가면 해당 쪽 0(`:222-240`) |
| `place_order` | method | `(Order) -> OrderResult` | LIMIT 만, 매도 예약수량 확인, 시장성이면 즉시 체결(`:242-295`) |
| `cancel_order` | method | `(order_id) -> bool` | `:297-299` |
| `get_order_status` | method | `(order_id) -> OrderStatus` | 대기 중이면 SUBMITTED, 아니면 `BrokerError`(`:301-311`) |
| `get_minute_bars` | method | `(ticker, day=None)` | 현재 분 이전 완료 봉만(`:313-319`) |

## 데이터 흐름
- **입력**: 생성 `scripts/eval/replay_parity.py:1114-1133`, `application/replay/day_replay.py:41`(타입·사용 `:166,197,281`). `bars` 는 종목별 `MinuteBar`(naive KST), `prev_close`/`limit_base` 는 가격제한 기준가(정규장 종가, `application/replay/prev_close.py:11`), `clock` 은 재생 시각.
- **처리**: 공개 호출마다 `_sync`(`:150-179`): 대기 주문별로 `checked` 이후~현재 분 이전 완료 봉을 훑어 매수는 `low <= limit` 이고 상한가 고정봉이 아니면 `min(limit, open)` 에 체결(잔액 부족 시 취소 + `rejections`), 매도는 `high >= limit` 이고 하한가 고정봉이 아니면 `max(limit, open)` 에 체결한다. 체결 ts 는 봉 끝(`:159`). `place_order` 는 호가로 즉시 체결을 판정한다(`:265-281`).
- **출력/부작용**: 인스턴스 상태(`_cash`, `_held`, `_avg`, `_open`, `fills`, `rejections`)만 바꾼다. 리플레이·패리티 스크립트가 `fills`/`rejections` 를 읽는다.
- **외부 의존**: `krx_quant_core.market.limits.limit_up_price/limit_down_price`, `krx_quant_core.market.ticks.tick_size`(`:32-33`).

## 상태·동시성
가변 상태는 위와 같다. `_deposit` 은 하루 종일 고정이다(T+2 예수금 흉내, `:17-21,66-69`). 시계는 외부 주입이며 락은 없다(단일 스레드 리플레이).

## 에러 처리
`BrokerError`: LIMIT 가격 없음(`:244-245`), 보유·예약 초과 매도(`:256-257`), 시장성 매수 잔액 부족(`:270-279`), 대기 목록에 없는 주문 조회(`:304-305`). 대기 매수가 체결 시점에 잔액이 모자라면 예외 없이 취소하고 `rejections` 에 남긴다(`:162-173`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `sim_broker.py:234` | bid 를 `price - tick_size(price)` 로 만든다. 가격대 경계(예: 2,000원, 틱 5원)에서는 1,995 가 되지만 실제 한 틱 아래는 1,999 다(core `market/ticks.py` `shift_ticks` docstring 95-100행). 경계 가격에서만 시장성 매도 체결가가 실제보다 낮다. | `shift_ticks(price, -1)` 을 쓴다. |
| 2 | Low | `sim_broker.py:244-245` | `order_type` 을 보지 않는다. `limit_price` 가 있는 MARKET 주문도 LIMIT 으로 처리한다. 실매매 경로는 MARKET 을 거부하므로(`interfaces/mcp/tools.py:916-921`) 현재 영향은 없다. | MARKET 이면 `BrokerError`. |
| 3 | Low | `sim_broker.py:301-311` | 체결·취소된 주문 조회가 `BrokerError` 인 것은 `KiwoomBroker` 와 같은 동작이다(의도된 패리티). 다만 부분 체결이 없어 `PARTIAL` 경로는 리플레이되지 않는다. | 의도라면 docstring 에 적는다. |

## 테스트
`tests/unit/infrastructure/test_sim_broker.py` — 현재 분 시가·1틱 스프레드, 현재 분 종가·고저 미사용, 시장성 매수 체결·포지션·현금, 이후 완료 봉에서만 대기 체결, 취소, 시장성 매도, 분봉 미래 은닉, 대기 체결 ts=봉 끝, 매도 예약 수량, 상한가 잠금 시 매수 불가, 시가 평가, 잔액 초과 거부(즉시·대기), `fills` 기록, 전일종가 기준 잠금, 평평한 봉이라도 한가 아니면 잠금 아님, `limit_base` 우선, 예수금 고정과 실잔액 체크. 간접: `tests/unit/application/replay/test_day_replay.py`, `tests/unit/scripts/test_replay_parity.py`.
비어 있는 시나리오: 가격대 경계 bid, 분봉이 없는 종목의 주문(호가 0 → 대기만).

## 관련
- `src/daytrade_it/application/replay/day_replay.py`, `prev_close.py`
- `scripts/eval/replay_parity.py`
- `src/daytrade_it/infrastructure/brokers/base.py`, `kiwoom_broker.py`
- `docs/superpowers/specs/2026-09-15-bayes-pipeline-optimization-design.md`(체결 규칙 출처, `:3-4`)
