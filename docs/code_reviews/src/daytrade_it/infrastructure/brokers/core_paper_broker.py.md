# `src/daytrade_it/infrastructure/brokers/core_paper_broker.py`

> 기준 커밋 `a5f240c` · 227줄 · 계층: infrastructure · 실매매 경로: 간접(현재 크론 데몬 `--paper` 의 주문 경로)

## 역할
`news_signal_poller.py --execute --paper` 에서 `AutoTrader` 에 넘기는 종이 브로커다. 시세·분봉은 실제 `KiwoomBroker` 에서 읽고, 주문·취소·상태·보유는 krx-quant-core `execution.paper.PaperBroker`(리플레이 엔진과 같은 체결 모델)가 처리한다(`core_paper_broker.py:1-29`). 2026-09-17 실매매 정지 이후 데몬이 종이 장부(`data/auto_trader_paper/`)를 쌓는 경로가 이것이다(CLAUDE.md, `scripts/news_signal_poller.py:723-748`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DEFAULT_PAPER_CASH` | 상수 | `Decimal(10_000_000)` | 종이 시작 현금(`:63`) |
| `CorePaperBroker` | class | `__init__(data_broker, *, cash=DEFAULT_PAPER_CASH, paper=None, clock=now_kst)` | `PaperBroker(fill_basis="through", latency_sec=0.0)` 기본(`:79-91`) |
| `connect`/`disconnect`/`is_connected` | method | 데이터 브로커에 위임 | `:95-103` |
| `get_quote` | method | `(ticker) -> Quote` | 실시세를 받아 `PaperBroker.on_quote` 에 먹이고 체결 기록(`:107-115`) |
| `get_minute_bars` | method | `(ticker, day=None)` | 데이터 브로커 위임(`:117-118`) |
| `get_account` | method | `() -> Account` | cash=buying_power=equity=종이 현금(`:122-125`) |
| `get_positions` | method | `() -> list[Position]` | 대기 주문 종목을 재호가 후 core 보유 반환(`:127-135`) |
| `place_order` | method | `(Order) -> OrderResult` | LIMIT 만, `round_to_tick(KOSPI)` 내림 후 core `submit`(`:139-174`) |
| `cancel_order` | method | `(order_id) -> bool` | `:176-184` |
| `get_order_status` | method | `(order_id) -> OrderStatus` | SUBMITTED/FILLED/CANCELLED, 모르는 id 는 `BrokerError`(`:186-214`) |

## 데이터 흐름
- **입력**: 생성 `scripts/news_signal_poller.py:742`(`CorePaperBroker(broker)`, broker 는 `KiwoomBroker`). 호출은 `AutoTrader`(`auto_trader.py` 의 `self._broker.*`)와 `execute_trade`(`interfaces/mcp/tools.py:1047`, `auto_trader.py:565-578` 에서 컨텍스트 주입).
- **처리**:
  1. `get_quote` → `KiwoomBroker.get_quote` → `PaperBroker.on_quote(ticker, clock(), bid, ask, last)`(`:108-112`) → 체결마다 `_record_fill`(`:222-227`, 현금 증감·`_Tracked.fill` 기록).
  2. `place_order` → `OrderIntent(price=int(round_to_tick(limit, KOSPI)))`(`:146-153`) → `PaperBroker.submit` → `_orders[ord_no]` 에 추적(`:154-162`).
  3. `get_order_status`/`get_positions` → `_refresh_resting` 가 대기 주문 종목을 다시 호가해(`:216-220`) 해당 시점에 체결 판정.
  4. core 체결 판정: 매수는 `ask <= limit` 이면 ask 에, 아니면 `last` 가 through 조건이면 limit 에 체결. 0 이하·비유한 호가는 무시한다(설치 core 0.7.0 `execution/paper.py:186-206`).
- **출력/부작용**: 프로세스 메모리 상태만 바꾼다(종이 현금·주문표·core 보유). 실주문 없음. 장부 파일은 `AutoTrader` 가 쓴다(`data/auto_trader_paper/`). 매 `get_quote` 는 키움 ka10004 실조회 1건이다.
- **외부 의존**: `krx_quant_core.execution.{paper,orders,events}`(0.7.0), `domain.services.tick_size`.

## 상태·동시성
가변 상태: `_cash`(`:89`), `_orders`(`:91`), 내부 `PaperBroker` 의 대기 주문·보유. 프로세스 재시작 시 모두 사라진다(종이 보유가 다음 날로 이어지지 않는다). 락 없음, 단일 이벤트 루프에서 동기 호출된다는 전제다.

## 에러 처리
- MARKET 또는 `limit_price` 없음 → `OrderRejectedError`(`:140-145`). core 거부(`ok=False`)도 `OrderRejectedError`(`:155-160`).
- 모르는 주문 id → `BrokerError`(`:188-189`).
- 데이터 브로커 예외(`BrokerError`)는 그대로 전파된다(`:108`, `:118`).
- `cancel_order` 는 이미 체결·취소됐거나 core `return_code != 0` 이면 False(`:177-182`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `core_paper_broker.py:193-201` vs `kiwoom_broker.py:344-348` | 종이 브로커는 체결 주문에 `FILLED` 와 체결가를 돌려주는데, 실브로커는 체결된 주문을 "목록에 없음"(`BrokerError`)으로 처리한다. 그래서 같은 `AutoTrader` 라도 종이 장부에는 가격이 있는 `fill` 이벤트가 남고(`auto_trader.py:684-698`) 실매매 장부에는 `*_resolved reason=gone` 만 남는다. docstring 은 "like KiwoomBroker"라고 적지만(`:25-27`) 모르는 id 에만 해당한다. 종이·실매매 장부를 비교하거나 전진 게이트 입력으로 쓸 때 이 비대칭을 알고 있어야 한다. | docstring 에 비대칭을 명시하거나, 실브로커 쪽에 체결 조회를 붙여 맞춘다(`kiwoom_broker.py.md` #3). |
| 2 | Low | `core_paper_broker.py:122-125` | `equity` 가 현금과 같고 보유 평가액을 빼먹는다. 주석은 AutoTrader 가 cash 만 쓴다고 한다(`:19-21`). 그러나 `execute_trade` 의 리스크 검사는 `get_account()` 를 읽는다(`tools.py:1005`). 그 검사가 equity 를 쓰는지는 미확인이다. | 보유×최근가를 더하거나, equity 를 쓰지 말라고 명시한다. |
| 3 | Low | `core_paper_broker.py:139-162` | 매수 시 종이 현금을 확인하지 않는다. `_cash` 가 음수가 될 수 있다. AutoTrader 가 진입 전에 현금을 확인하므로(`auto_trader.py:491,547,807`) 지금은 문제 없다. | core `submit` 의 가드 사용 여부를 확인하거나 여기서 막는다. |
| 4 | Low | `core_paper_broker.py:216-220` | `get_positions`/`get_order_status` 가 대기 주문 종목마다 키움 시세를 실조회한다. 대기 주문이 많으면 호출 수가 늘어난다(키움 호출 제한은 미확인). | 같은 틱 안 중복 호가를 캐시한다. |

의도된 동작(문제 아님): 비용 미차감 현금(`:19-21`), 부분 체결 없음(`:23-24`), MARKET 거부(`:27`).

## 테스트
`tests/unit/infrastructure/test_core_paper_broker.py` — 대기 후 다음 호가에 체결, ask 미달 시 대기 유지, 취소, 보유 초과 매도 거부, 매도 후 현금 실현, MARKET 거부, 모르는 id 예외, 분봉·연결 위임, 상태·보유 조회 시 재호가, 틱 반올림이 KiwoomBroker 와 같음.
비어 있는 시나리오: 상·하한가(한쪽 호가 0) 시세, `last=None`(through 판정 꺼짐), 현금 초과 매수, 재시작 후 상태 소실.

## 관련
- `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`, `base.py`
- `scripts/news_signal_poller.py`(`--paper` 배선), `src/daytrade_it/application/trading/auto_trader.py`
- krx-quant-core `execution/paper.py`
