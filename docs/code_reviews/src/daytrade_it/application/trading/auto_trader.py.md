# `src/daytrade_it/application/trading/auto_trader.py`

> 기준 커밋 `a5f240c` · 1002줄 · 계층: application · 실매매 경로: 예

## 역할
뉴스 BUY 신호를 받아 1주 지정가로 진입하고 15:00 부터 그날 산 몫만 청산하는 실행기다. 뉴스 데몬(`scripts/news_signal_poller.py:742`, `:750`)과 리플레이(`src/daytrade_it/application/replay/day_replay.py:289`)가 같은 클래스를 쓴다. 상태는 거래일별 append-only JSONL 장부(`data/auto_trader/` 또는 종이매매 `data/auto_trader_paper/`)에 남고, 재시작 시 장부를 다시 읽어 이어받는다(`auto_trader.py:470-478`). 진입은 `interfaces/mcp/tools.execute_trade` 를 거치고(`:562-578`), 청산·불타기는 브로커에 직접 지정가를 낸다(`:832-840`, `:981-989`). 2026-09-17 부터 데몬은 `--paper` 라 브로커는 `CorePaperBroker` 다(`scripts/news_signal_poller.py:742`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TradingLimits` | frozen dataclass | 필드 22개 (`:93-154`) | 진입·청산·불타기 한도. 기본값: 동시 5, 일 10, 진입 09:00:30~14:30, 미체결 TTL 5분, 청산 15:00, VWAP 이탈 청산 on, 본절·주춤·불타기 off |
| `limits_to_strings` | 함수 | `(TradingLimits) -> dict[str,str]` | 장부 `baseline.limits` 직렬화 (`:160-177`) |
| `limits_from_strings` | 함수 | `(Mapping[str,str]) -> TradingLimits` | 역직렬화. 모르는 키 무시, 빠진 키는 오늘 기본값 (`:198-206`) |
| `rank_batch` | 함수 | `(list[(signal, surprise, score)]) -> list[signal]` | surprise 내림차순, 동점이면 score 내림차순 (`:242-248`) |
| `vwap_exit_hit` | 함수 | `(bars, entry, now, gap, min_gain) -> (hit, close, vwap)` | 완료된 정규장 1분봉으로 VWAP 이탈 판정 (`:251-264`) |
| `breakeven_stop_hit` | 함수 | `(bars, entry, now, arm_gain, buffer, entered_at) -> (hit, peak_gain, close)` | 본절 손절 (`:297-322`) |
| `stall_exit_hit` | 함수 | `(bars, entry, now, min_gain, stall_minutes, entered_at) -> (hit, gain)` | 주춤 익절 (`:325-355`) |
| `add_on_hit` | 함수 | `(bars, entry, now, min_gain) -> bool` | 불타기 조건 (`:358-369`) |
| `AutoTrader` | 클래스 | `(broker, ledger_dir, *, live, limits=None, clock=now_kst)` | 실행기 본체 (`:405-425`) |
| `AutoTrader.enter` | async 메서드 | `(TradingSignal) -> None` | 진입 게이트 후 `execute_trade` (`:505-605`) |
| `AutoTrader.manage` | 메서드 | `() -> None` | 체결 폴링, 미체결 취소, 조기 청산 또는 15:00 청산. 매 틱 호출 (`:634-649`) |
| `AutoTrader.flatten` | 메서드 | `() -> None` | 미체결 진입·불타기 취소 후 자기 몫 매도 (`:933-948`) |
| `AutoTrader.report_leftovers` | 메서드 | `() -> dict[str,int] \| None` | 종료 시 남은 보유를 `overnight_positions` 로 기록 (`:922-931`) |

## 데이터 흐름
- **입력**:
  - `enter(signal)`: `scripts/news_signal_poller.py:521`, `:534`(`enter_batch`), `day_replay.py:349`, `:365`. `TradingSignal`(BUY, `expires_at` KST aware).
  - `manage()`: 폴러 루프 30초마다(`scripts/news_signal_poller.py:782`), 리플레이 타임라인(`day_replay.py:304`).
  - `report_leftovers()`: `scripts/news_signal_poller.py:850`(15:30 이후 종료 시), `day_replay.py:369`.
  - `rank_batch`: `scripts/news_signal_poller.py:528`, `day_replay.py:361`. `vwap_exit_hit`·`add_on_hit`·`limits_from_strings`: `scripts/eval/replay_parity.py:1029`, `:886`, `:151`.
  - `_own_holdings()` 는 비공개지만 폴러가 직접 부른다(`scripts/news_signal_poller.py:788`).
  - 시간: `clock()` 은 KST aware(`now_kst`). 분봉 `MinuteBar.ts` 는 tz-naive KST(`infrastructure/brokers/base.py:283-286`)라 비교 전에 `now.replace(tzinfo=None)` 한다(`:255`, `:291`, `:360`). 가격은 `Decimal` 원.
- **처리**:
  1. `enter` → `_ensure_day`(장부 재생, `:470-478`) → 방향·시간창·중복·일일 한도(`:514-521`) → `_ensure_baseline`(최초 1회 보유 스냅샷·git sha·한도·예수금 기록, `:480-501`) → 원래 보유 종목 거부(`:525`) → `_open_position_count`(`:616-630`) → 호가(`:534`)·명목 상한(`:540`) → 예수금 − 오늘 약정(`_committed`, `:607-614`) ≥ ask×1.01(`:552`) → dry-run 이면 `entry_dry_run` 기록(`:555-560`) → `MCPToolContext` 를 매번 새로 세우고(`:565-574`) `execute_trade(LIMIT, ask)`(`:576`) → `entry_submitted`/`entry_refused`/`entry_unknown`.
  2. `manage` → `_poll_fills`(`:653-682`) → 진입·불타기 TTL 취소(`:639-645`) → 15:00 이후 `flatten`, 이전엔 `_early_exits`(`:646-649`).
  3. `_early_exits` → `_own_holdings`(`:904-920`) → 종목별: 이미 청산 중이면 `_exit_or_retry`, 아니면 1분 간격으로 분봉 조회 → VWAP → 주춤 → 본절 순 판정 → 적중 시 `exit_signal` 기록·불타기 취소·`_sell`(`:702-794`). 미적중이면 불타기 판정(`:768-776`).
  4. `_exit_or_retry` → 직전 매도 후 1분 지나면 이전 주문 취소 시도 후 재매도(`:950-961`). `_sell` 은 매수1호가 × (1 − 0.5%×시도, 최대 2%)(`:972-974`).
- **출력/부작용**:
  - 장부 `ledger_dir/YYYY-MM-DD.jsonl` 이벤트: `baseline`, `entry_dry_run`, `entry_refused`, `entry_unknown`, `entry_submitted`, `entry_cancelled`, `entry_resolved`, `fill`, `exit_signal`, `exit_submitted`, `exit_failed`, `exit_dry_run`, `exit_resolved`, `add_on_*`, `overnight_positions`. 각 행에 `ts`(KST ISO), `live`.
  - 브로커 주문(지정가만): 진입은 `execute_trade` 경유, 청산·불타기는 `place_order` 직접.
  - 전역 상태: `MCPToolContext.set_instance(...)`(`:565`) — 프로세스 전역 싱글턴을 진입마다 덮는다.
  - 서브프로세스: `git rev-parse HEAD`(`:209-223`, timeout 5초).
- **외부 의존**: `BrokerInterface`(get_positions/get_account/get_quote/get_minute_bars/get_order_status/cancel_order/place_order), `interfaces.mcp.tools`(`execute_trade`, `_KILL_SWITCH_PATH`, `_DART_DB_PATH`), `RiskManager`/`RiskConfig`, `DartDisclosureDB`(krx-quant-core 재수출), `shared.killswitch.stop_file_active`.

## 상태·동시성
- `_DayState`(`:226-239`): baseline, entries, 열린 진입/불타기/청산 주문, exits, never_filled, exit_attempts. 장부 이벤트를 `_apply` 로 재생해 만든다(`:439-465`). 날짜가 바뀌면 새로 만든다(`:471-474`).
- `_last_exit_check`, `_last_fill_check` 는 메모리만(`:423-425`): 재시작 직후 첫 점검은 즉시 돈다.
- 단일 스레드 전제. `enter` 는 async 지만 내부 브로커 호출은 동기다. 프로세스 단일성은 폴러의 `InstanceLock`(`scripts/news_signal_poller.py:587-604`)이 보장하고, 이 클래스 자체에는 락이 없다. 같은 `ledger_dir` 를 두 프로세스가 쓰면 장부가 섞인다.
- `MCPToolContext` 전역 싱글턴을 덮어쓰므로 같은 프로세스에서 다른 MCP 호출과 공존하지 못한다.

## 에러 처리
- 브로커 호출은 거의 전부 `except Exception` 으로 잡고 로그 후 그 틱을 건너뛴다(N-2 원칙, 문서 `:37-38`).
- `execute_trade` 의 `ValueError` 는 사전 거부(`entry_refused`), 그 밖의 예외는 결과 불명(`entry_unknown`) — 그 종목은 그날 재시도하지 않는다(`:579-589`).
- `get_order_status` 실패: `_poll_fills` 에서 진입은 무시(`:675-679`), 청산은 `exit_resolved(reason=gone)` 처리. `_cancel_entry`·`_cancel_add_on` 에서는 예외를 "체결 또는 소멸"로 보고 `*_resolved` 로 닫는다(`:852-856`, `:878-884`).
- 분봉 `NotImplementedError` 면 조기 청산 전체를 포기하고 15:00 청산에 맡긴다(`:730-731`).
- DART 조회 실패는 fail-closed(불타기 거부, `:821-827`, `:382-383`).
- 재시도·백오프: 청산만 `exit_retry_after`(1분) 간격 재가격(최대 2% 할인). 타임아웃은 브로커 구현에 맡긴다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `auto_trader.py:904-920`, `:715-718`, `:950-961` | 청산이 체결된 뒤에도 종목이 `entries` 에 남고 "청산 완료" 상태가 없다. `_own_holdings` 는 `held − baseline` 만 보므로, 같은 날 같은 계좌에서 그 종목을 새로 산 주식(scalp-it 은 같은 키움 계좌·현금을 쓴다, CLAUDE.md "실매매 안전")이 생기면 `ticker in exits` 경로(`:716-717`) 또는 15:00 `flatten` 이 1분마다 그 주식을 매수1호가 아래(시도 횟수만큼 할인)로 판다. C-2 "사용자 주식은 팔지 않는다"(`:27-30`)는 baseline 이전 보유만 지킨다. 지금은 `--paper` 라 종이 브로커 보유만 보여 잠복 상태이고, 실매매 재개 시 드러난다. | 청산 체결(포지션 0 확인 또는 `fill` SELL) 시 `exit_done` 이벤트를 기록하고 그 종목을 `_own_holdings` 에서 영구 제외한다. 회귀 테스트: 청산 체결 → 같은 종목 보유 재등장 → 매도 없음. |
| 2 | Medium | `auto_trader.py:956-961` | 재가격 시 이전 매도의 취소 결과를 확인하지 않고(`cancel_order` 반환값 무시, 예외도 로그만) 곧바로 새 매도를 낸다. 수량은 같은 틱 앞부분에서 읽은 보유(`:942`, `:712`)라, 그 사이 이전 주문이 체결되면 이중 매도가 된다. 보유가 없으면 브로커가 거부하지만 #1 처럼 같은 종목 다른 보유가 있으면 팔린다. | `cancel_order` 가 True 일 때만 재매도하고, 실패하면 `get_order_status` 로 남은 수량을 확인한 뒤 결정한다. |
| 3 | Medium | `auto_trader.py:878-884` | `_cancel_entry` 는 `get_order_status` 의 모든 예외를 "체결 또는 소멸"로 보고 `entry_resolved` 로 닫는다. 키움 구현은 미체결 목록 조회 실패(네트워크·429)도 같은 `BrokerError` 로 올린다(`infrastructure/brokers/kiwoom_broker.py:337-348`). 일시 오류면 주문은 살아 있는데 취소 시도 없이 추적이 끝나고, 슬롯도 풀린다(`_open_position_count` 가 pending 으로 세지 않음, `:628`). `flatten` 의 미체결 취소(`:938-939`)에서도 빠져 14:30 이후·15:20 동시호가에 체결될 수 있다. `_poll_fills` 주석(`:675-676`)이 경계한 상황이 TTL 경로에서는 그대로 남아 있다. | "Order not found" 와 조회 실패를 구분하는 예외 타입을 브로커에서 내고, 조회 실패면 `cancel_order` 를 먼저 시도한다. |
| 4 | Low | `auto_trader.py:672-682`, `:688-700` | 키움 `get_order_status` 는 미체결 목록에 없으면 예외라(`kiwoom_broker.py:344-348`), 실매매에서는 진입 체결 시 `remaining_quantity == 0` 상태를 볼 기회가 거의 없다. `fill` 행은 사실상 종이 브로커에서만 남는다. 모듈 문서(`:47-50`)가 일부 밝히지만 "forward gate 가 실제 체결로 채점한다"는 설명은 실매매 장부에는 해당하지 않는다. | 문서에 "실매매는 fill 행 없음, 체결 조회 TR(kt00007 등) 필요"를 명시하거나 체결 조회를 붙인다. |
| 5 | Low | `auto_trader.py:756`, `:767`, `:778-784` | 주춤 익절은 `close` 에 수익률(gain)을, 본절은 `vwap` 에 최고 수익률(peak_gain)을 넣어 `exit_signal` 행에 기록한다. 장부 필드 의미가 reason 에 따라 바뀐다. 두 규칙은 기본 꺼짐(`:137`, `:144`). | `gain`/`peak_gain` 필드를 따로 둔다. |
| 6 | Low | `auto_trader.py:565-574` | 진입마다 프로세스 전역 `MCPToolContext` 를 덮어쓴다. 폴러 한 프로세스에서는 문제없지만 같은 프로세스에 MCP 서버가 함께 뜨면 그쪽 컨텍스트가 바뀐다. | `execute_trade` 에 컨텍스트를 인자로 넘기는 경로를 둔다. |
| 7 | Low | `auto_trader.py:611-613` | `_committed` 는 `entry_unknown` 행(`limit` 없음)을 0원으로 센다. 결과 불명 주문이 실제로 살아 있으면 예수금 점검이 그만큼 느슨하다. | `entry_unknown` 에도 시도한 지정가를 기록한다. |

## 테스트
- `tests/unit/application/trading/test_auto_trader.py`(47건): 진입 게이트, 동시·일일 한도, TTL 취소, 15:00 청산·재가격, 재시작 복구, 킬스위치 비차단 청산, 예수금, VWAP 청산, 체결 폴링, 불타기, 한도 직렬화, baseline.
- `tests/unit/application/trading/test_exit_rules_stall_breakeven.py`(13건): 주춤·본절 순수 함수.
- 간접: `tests/unit/application/replay/test_day_replay.py`, `tests/unit/scripts/test_replay_parity.py`.
- 비어 있는 시나리오: 청산 체결 뒤 같은 종목 보유 재등장(#1), 재가격 중 이전 주문 체결(#2), `_cancel_entry` 의 일시 조회 오류(#3), `MinuteBar.ts` 에 다른 날짜 봉이 섞인 입력(키움 구현은 걸러 주지만 `BrokerInterface` 계약으로는 보장되지 않음).

## 관련
- [`scripts/news_signal_poller.py`](../../../../../../scripts/news_signal_poller.py) — 호출자, 락·킬스위치
- [`src/daytrade_it/interfaces/mcp/tools.py`](../../../../../../src/daytrade_it/interfaces/mcp/tools.py) — `execute_trade`
- [`src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`](../../../../../../src/daytrade_it/infrastructure/brokers/kiwoom_broker.py), [`core_paper_broker.py`](../../../../../../src/daytrade_it/infrastructure/brokers/core_paper_broker.py)
- [`src/daytrade_it/application/replay/day_replay.py`](../../../../../../src/daytrade_it/application/replay/day_replay.py)
- [`src/daytrade_it/application/research/forward_gate.py`](../../../../../../src/daytrade_it/application/research/forward_gate.py) — 장부 소비자
