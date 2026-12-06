# `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`

> 기준 커밋 `a5f240c` · 579줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
`kiwoom_client.KiwoomAPI`(raw `**kwargs -> dict` 래퍼)를 `BrokerInterface` 로 감싸는 키움 REST 어댑터다. 요청 바디를 만들고 응답 dict 를 `Account`/`Position`/`OrderResult`/`OrderStatus`/`Quote`/`MinuteBar` 로 방어적으로(`.get` + 기본값) 매핑한다(`kiwoom_broker.py:7-15`). 크론 데몬 `scripts/news_signal_poller.py:674` 가 직접 생성해 실매매(`--confirm-real`)에서는 주문까지, `--paper` 에서는 시세·분봉 읽기 전용 데이터 브로커로 `CorePaperBroker` 에 넘긴다(`scripts/news_signal_poller.py:742`). 현재 `data/live_STOP` 으로 실주문은 정지 상태다(CLAUDE.md).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `KiwoomBroker` | class | `__init__(api: KiwoomAPI, account_no: str \| None = None)` | 어댑터 본체. `account_no` 는 `Account.account_id` 표시용(`:206-209`) |
| `KiwoomBroker.connect` | method | `() -> bool` | `api.login()`(토큰 발급). 실패 시 False(`:213-222`) |
| `KiwoomBroker.disconnect` | method | `() -> None` | `api.close()` 만 호출, 토큰 revoke 하지 않음(`:224-240`) |
| `KiwoomBroker.get_account` | method | `() -> Account` | kt00001 `deposit_detail(qry_tp="3")`(`:248-254`) |
| `KiwoomBroker.get_positions` | method | `() -> list[Position]` | kt00018 `evaluation_balance_detail`(`:256-270`) |
| `KiwoomBroker.place_order` | method | `(order: Order) -> OrderResult` | kt10000/kt10001(`:274-293`) |
| `KiwoomBroker.cancel_order` | method | `(order_id: str) -> bool` | ka10075 조회 후 kt10003(`:295-333`) |
| `KiwoomBroker.get_order_status` | method | `(order_id: str) -> OrderStatus` | ka10075 미체결 목록에서 찾음, 없으면 `BrokerError`(`:335-348`) |
| `KiwoomBroker.get_quote` | method | `(ticker: str) -> Quote` | ka10004 `stock_quote`(`:358-364`) |
| `KiwoomBroker.get_minute_bars` | method | `(ticker, day=None) -> list[MinuteBar]` | ka10080 1분봉 첫 페이지, 그날 것만 오름차순(`:366-399`) |
| `normalize_code` | 재수출 | `krx_quant_core.market.codes.normalize_code` | `"A041830" -> "041830"`(`:88`, `:153-155`) |
| `_to_decimal` | 모듈 함수(비공개) | `(value, default="0") -> Decimal` | 콤마 제거, 앞 부호 `+/-` 제거, 실패 시 기본값(`:158-184`) |

## 데이터 흐름
- **입력**:
  - 생성: `scripts/news_signal_poller.py:669-674`(env `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET`, `GPTQ_KIWOOM_IS_MOCK` 기본 true), `infrastructure/brokers/factory.py:191`(런타임 미사용, 테스트만).
  - 호출자: `application/trading/auto_trader.py:484,491,547,623,673,729,807,832,853,861,879,889,907,958,981`, `interfaces/mcp/tools.py:976,1005-1006,1047,1105,1131,1167`, `application/signals/entry_filter.py:106`·`news_entry.py:60`(BrokerInterface 인자), `core_paper_broker.py:153,163`(시세·분봉 위임).
  - `Order.ticker` 는 6자리 코드, `limit_price` 는 KRW `Decimal`, 수량은 정수 주(`base.py:142-189`).
- **처리**:
  - 주문: `place_order` → `_build_order_kwargs`(`:403-440`; LIMIT 은 `round_to_tick(limit, KOSPI)` 로 **내림** 후 `ord_uv` 정수 문자열, `domain/services/tick_size.py:51-60`) → `api.order.buy_order/sell_order` → `_map_order_result`(`:488-514`, `ord_no` 없으면 `OrderRejectedError`).
  - 취소: `unfilled_orders` → `_find_unfilled`(앞 0 무시 비교, `:350-356`) → 행의 `stk_cd`·잔량으로 kt10003 바디 구성(`:321-326`) → `return_code == 0` 이면 True(`:332-333`).
  - 상태: `unfilled_orders` → `_map_order_status`(`:516-547`; 미체결 목록에 있으면 잔량이 0 이하로 계산돼도 전량 잔량으로 보고, `:533-538`).
  - 시세: `_map_quote`(`:549-573`), 분봉: `cntr_tm` 14자리 KST 파싱 후 `day` 일치분만(`:382-399`).
- **출력/부작용**: 네트워크(키움 REST, kiwoom-client 경유). 반환 시각은 `now_kst()`(tz-aware KST). `MinuteBar.ts` 는 naive KST(`base.py:284`). 파일·DB 쓰기 없음. 로그: 접속 실패·취소 실패·파싱 실패 경고(`:183,218,239,311,316,330`).
- **외부 의존**: `kiwoom-client>=0.4.0`(`pyproject.toml:46`), `krx-quant-core==0.7.0`(`pyproject.toml:48`), `domain.services.tick_size`, `shared.errors`.
- **필드·값 출처(판정 아님, 출처 표기)**:

| 항목 | 값 | 출처 | 근거 |
|---|---|---|---|
| TR 코드 | kt10000/kt10001/kt10003/ka10075/kt00001/kt00018/ka10004/ka10080 | kiwoom-client 메서드 고정값 | `kiwoom_client/domestic/order.py:26,44`, `account.py:44,80,170`, `market.py:26`, `chart.py:44` (설치본 0.4.0) |
| 비정상 `return_code` → 예외 | `KiwoomAPIError` | kiwoom-client | `kiwoom_client/base.py:112-120` |
| `dmst_stex_tp` | `"KRX"` | core `kiwoom_spec.DEFAULT_EXCHANGE` | `kiwoom_broker.py:83,120`; 설치 core 0.7.0 `kiwoom_spec.py:121`(실주문 확인 표기) |
| 지정가 `trde_tp` | `"0"` | core `TRDE_TP_LIMIT` | `:84,121`; core `kiwoom_spec.py:113` |
| 시장가 `trde_tp` | `"03"` | core `TRDE_TP_MARKET`, `TRDE_TP_MARKET_VERIFIED = False` | `:85,122`; core `kiwoom_spec.py:115,119` |
| 주문유형 필드명 `trde_tp` | — | 로컬 상수(kiwoom-client README 기준) | `:124-128` |
| `stk_cd`/`ord_qty`/`ord_uv` | — | 로컬 리터럴(README), scalp-it 실주문으로 확인됐다고 docstring 기재 | `:57,414-416,439` |
| 취소 바디 `orig_ord_no`/`cncl_qty` | — | 로컬 상수(키움 공식 스펙 JSON c7a3d25), 2026-11-16 스모크 rc=0 이라고 주석 기재 | `:130-139`. 핀된 core 0.7.0 docstring 은 아직 `org_ord_no`/`ord_qty`(`kiwoom_spec.py:18,94`)로 낡았다. core v0.9.0(a8d6ffb)은 로컬 상수와 같다(`krx-quant-core` `kiwoom_spec.py:113,162-165`) |
| 응답 리스트 키 | `acnt_evlt_remn_indv_tot`, `oso` | core `BALANCE_ROWS_KEY`/`UNFILLED_ROWS_KEY` | `:82,86,150-151`; core `kiwoom_spec.py:107,109` |
| kt00018 바디 | `qry_tp="1", dmst_stex_tp="KRX"` | 로컬 리터럴, core docstring 과 일치 | `:266`; core `kiwoom_spec.py:98` |
| ka10075 바디 | `all_stk_tp="0", trde_tp="0", stex_tp="0"` | 로컬 리터럴, core docstring 과 일치 | `:309,338`; core `kiwoom_spec.py:102` |
| kt00001 바디·응답 필드 | `qry_tp="3"`, `entr`, `100stk_ord_alow_amt`, `ord_alow_amt`, `tot_est_amt` | 로컬, 미검증이라고 docstring 이 명시 | `:251,447-461` |
| kt00018 행 필드 | `rmnd_qty`, `pur_pric`/`avg_prc`, `cur_prc`, `stk_cd` | 로컬(scalp-it 동일 TR 이라고 기재) | `:259-262,478-482` |
| ka10075 행 필드 | `ord_no`, `ord_qty`, `oso_qty`/`ord_remnq`, `cntr_qty`/`exec_qty`, `cntr_pric`, `stk_cd` | 로컬, `oso_qty` 는 scalp-it 이 읽는 필드라고 기재 | `:324,354,524-545` |
| ka10004 필드 | `buy_fpr_bid`/`sel_fpr_bid`(2026-09-13 실조회 확인 기재), `cur_prc`, `now_trde_qty` | 로컬 | `:165-168,557-561` |
| ka10080 파라미터·필드 | `tic_scope="1"`, `upd_stkpc_tp="1"`, `stk_min_pole_chart_qry`, `cntr_tm`, `open_pric`… | 로컬, scalp-it `adapters/kiwoom.py`(실검증) 를 따른다고 기재 | `:369-396` |
| 부호 제거 | `.lstrip("+-")` | 로컬 `_to_decimal`. core `strip_sign`(`kiwoom_spec.py:130-149`)과 같은 규칙이나 Decimal 반환·예외 없음 | `:179` |

## 상태·동시성
가변 상태는 `_connected` 한 개다(`:209,221,240`). 락 없음. 동기 메서드이며 async 래퍼 없이 데몬 이벤트 루프에서 직접 호출된다(블로킹 HTTP, 호출부 확인은 `auto_trader.py` 범위). 토큰은 kiwoom-client 내부가 보관하며 `disconnect` 는 revoke 하지 않는다(scalp-it 과 appkey·토큰 공유, `:225-235`, CLAUDE.md "실매매 안전").

## 에러 처리
- `connect`: 모든 예외를 잡아 False(`:215-220`).
- `get_account`/`get_positions`/`get_quote`/`get_minute_bars`/`get_order_status`: 예외를 `BrokerError` 로 감싸 던진다(`:252-253,267-268,362-363,379-380,339-342`). `get_order_status` 는 목록에 없을 때도 같은 `BrokerError` 를 던진다(`:348`).
- `place_order`: **모든** 예외(키움 거부·네트워크 타임아웃 구분 없음)를 `OrderRejectedError` 로 바꾼다(`:283-291`).
- `cancel_order`: 조회·취소 실패를 로그 후 False(`:310-312,327-331`).
- 응답 숫자 파싱 실패는 경고 후 기본값(`:182-184`).
- 재시도·백오프·타임아웃 설정 없음(kiwoom-client 기본값에 의존, 미확인).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `kiwoom_broker.py:283-291` | `place_order` 가 httpx 타임아웃·연결 끊김까지 `OrderRejectedError` 로 바꾼다. 주석은 "broker down 과 rejected 를 구분하려고"라 하지만 실제로는 구분이 사라진다. 서버가 접수한 뒤 응답만 잃으면 주문은 살아 있는데 호출자는 거부로 기록한다 — add-on 은 `add_on_failed`(`auto_trader.py:841-844`), 청산은 `exit_failed`(`auto_trader.py:990-993`)로 남고 `order_id` 가 없어 취소 대상에서 빠진다. 진입 경로만 `entry_unknown` 으로 따로 다룬다(`auto_trader.py:584-589`). | `KiwoomAPIError`(rc≠0)만 `OrderRejectedError` 로, 그 밖의 예외는 "결과 불명" 예외로 올리고 호출자가 ka10075 로 대조하게 한다. |
| 2 | Medium | `kiwoom_broker.py:309,321-326` | 취소 수량 `cncl_qty` 를 직전 ka10075 조회의 잔량으로 보낸다. 조회와 취소 사이에 부분 체결되면 실제 잔량보다 큰 수량을 보낸다. 이때 키움 동작(거부/잔량 취소)은 미확인. 공식 스펙상 `cncl_qty="0"` 은 잔량 전부 취소다(`:133`). | 실서버 조회 스모크(CLAUDE.md 연구 절차의 브로커 가설 규칙)로 `"0"` 동작을 확인한 뒤 `"0"` 으로 바꾸는 것을 검토한다. |
| 3 | Medium | `kiwoom_broker.py:337-348`, `:516-547` | `get_order_status` 는 FILLED/CANCELLED 를 돌려주지 못하고, "조회 API 실패"(`:340`)와 "미체결 목록에 없음"(`:348`)을 같은 `BrokerError` 로 던진다. 호출자는 예외면 무조건 해소로 기록한다(`auto_trader.py:673-679` exit 는 `reason="gone"`, `:853-856`, `:879-884`). 그래서 일시 장애 한 번에 청산 주문이 해소된 것으로 빠지고, 실매매 원장에는 체결가가 있는 `fill` 이벤트가 남지 않는다(`auto_trader.py:684-698`). | "없음"은 별도 예외(예: `OrderNotFoundError`)로 나누고, 체결가는 kiwoom-client `account.filled_orders`(`kiwoom_client/domestic/account.py:46`)로 채운다. |
| 4 | Medium | `kiwoom_broker.py:410-412`; `base.py:169` | 어댑터는 MARKET 주문을 미검증 코드 `"03"`(core `TRDE_TP_MARKET_VERIFIED = False`, `kiwoom_spec.py:119`)으로 그대로 보낸다. `Order.order_type` 기본값도 MARKET 이다. 거부는 `execute_trade` 한 곳에만 있다(`interfaces/mcp/tools.py:916-921`). `auto_trader` 의 add-on·청산(`:832-840`, `:981-989`)과 `close_position`(`tools.py:1122-1131`)은 어댑터를 직접 부르며, 지금은 LIMIT 을 명시해 안전하다. 테스트는 MARKET 코드 전송을 기대값으로 고정한다(`tests/unit/infrastructure/test_kiwoom_broker.py` `test_sell_market_order_uses_market_type_code`). | 어댑터에서 `not TRDE_TP_MARKET_VERIFIED` 이면 `OrderRejectedError` 를 던지고 테스트를 거부 기대로 바꾼다. |
| 5 | Low | `kiwoom_broker.py:266,309,338` | kt00018·ka10075 의 첫 페이지만 읽는다(`cont_yn`/`next_key` 미사용). 계좌를 scalp-it 과 공유하므로(CLAUDE.md) 미체결 목록에 scalp-it 주문이 섞인다. 페이지 크기는 미확인이며, 넘치면 daytrade 주문이 "없음"으로 판정돼 #3 경로로 빠진다. | 연속조회를 따라가거나, 최소한 `cont_yn == "Y"` 면 경고를 남긴다. |
| 6 | Low | `kiwoom_broker.py:557-561` | `get_quote` 는 ka10004(호가)를 쓰는데 `cur_prc`·`now_trde_qty` 가 이 TR 응답에 있는지는 미확인이다(core 는 현재가 TR 을 ka10001 로 적는다, `kiwoom_spec.py:100-101`). 없으면 `last_price=None` 이 되고, `CorePaperBroker` 의 `last` 기반 대기 체결 판정이 꺼진다(`core_paper_broker.py:154-157`). | 실조회 응답 키로 확인하고 결과를 docstring 에 적는다. |
| 7 | Low | `kiwoom_broker.py:52-55,113-119` | docstring 이 낡았다. `get_positions (line ~220, filled_position(...))` 는 지금 `:266 evaluation_balance_detail` 이다. "22 live order fills 로 검증"(`:116-117`)은 `:59-63` 정정(8건만 성공)과 모순된다. | 정정 문구에 맞춰 고친다. |
| 8 | Low | `kiwoom_broker.py:179` | `_to_decimal` 이 모든 필드의 앞 부호를 지운다. 가격·수량에는 맞지만, 계좌 금액 필드(`entr` 등)가 음수(미수)일 수 있다면 부호가 뒤집힌다(미확인). | 계좌 필드는 부호를 보존하는 별도 파서를 쓴다. |
| 9 | Low | `kiwoom_broker.py:415` | 주문 `stk_cd` 는 정규화하지 않은 `order.ticker` 를 그대로 보낸다. 보유 조회는 `normalize_code` 를 거친다(`:482`). 호출자는 6자리를 넘기므로 현재는 문제 없다. | `normalize_code(order.ticker)` 로 맞춘다. |
| 10 | Low | `kiwoom_broker.py:545` | `filled_avg_price` 를 ka10075 `cntr_pric` 에서 읽는다. 이 값이 평균 체결가인지 최근 체결가인지는 미확인이다. | 필드 의미를 확인해 이름·docstring 에 적는다. |

## 테스트
`tests/unit/infrastructure/test_kiwoom_broker.py` — connect 성공/실패, revoke 없는 disconnect, 미접속 가드, 매수 지정가 필드명, 매도 시장가 코드, 취소 공식 kt10003 필드, 취소 대상 없음/실패, 주문 결과 매핑·거부·`ord_no` 누락, 계좌·보유(kt00018, 코드 정규화), 부분 체결 상태, 0-패딩 무시 매칭, 미체결 행을 완료로 보고하지 않음, 상태 미발견 예외, 시세 매핑·실패, 분봉 그날·오름차순·부호 제거·실패, 실제 httpx 미사용. 간접: `tests/unit/application/trading/test_auto_trader.py`, `tests/unit/scripts/test_news_signal_poller.py`(KiwoomBroker 를 대체 객체로 바꿈, `:74`).
비어 있는 시나리오: 주문 POST 타임아웃(결과 불명), 조회~취소 사이 부분 체결(cncl_qty 경합), 연속조회 페이지, MARKET 을 어댑터에서 거부하는 경우, 실패 조회와 "없음"의 구분.

## 관련
- `src/daytrade_it/infrastructure/brokers/base.py`, `core_paper_broker.py`, `factory.py`
- `src/daytrade_it/application/trading/auto_trader.py`, `src/daytrade_it/interfaces/mcp/tools.py`
- `scripts/news_signal_poller.py`, `scripts/spikes/kiwoom_mock_spike.py`
- krx-quant-core `execution/kiwoom_spec.py`(설치 0.7.0 / 레포 v0.9.0), kiwoom-client `domestic/{order,account,market,chart}.py`
- `docs/adr/006-kiwoom-broker.md`, `docs/spikes/003-kiwoom-mock-trading.md`
