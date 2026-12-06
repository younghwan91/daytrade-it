# `src/daytrade_it/application/signals/entry_filter.py`

> 기준 커밋 `a5f240c` · 177줄 · 계층: application · 실매매 경로: 예

## 역할
뉴스 BUY 쌍에 붙는 추격 금지 필터(R17)다. 현재가가 전일 종가 대비 +3%(`MAX_PRE_ENTRY_MOVE`) 이하일 때만 `SignalSource.TECHNICAL` BUY 를 내고, 그것이 `SignalGenerator.combine_signals` 의 두 번째 입력이 된다. 2026-10-13 세션부터 전일 종가는 KRX 정규장 종가(분봉 09:00 <= ts < 15:33 마지막 봉)이고, 분봉이 없거나 오래됐으면 일봉 종가로 폴백한다(`:19-33`, `:88-101`). 라이브(`news_entry.build_entry_candidate`)와 리플레이(`application/replay/prev_close.py`)가 `choose_prev_close` 하나를 공유한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MAX_PRE_ENTRY_MOVE` | 상수 | `Decimal("0.03")` | 추격 상한. 리플레이가 런타임에 바꿔 끼운다(`day_replay.py:223`) |
| `LOOKBACK_DAYS` | 상수 | `10` | 일봉·정규장 봉 검색 달력일 |
| `REGULAR_CLOSE_FROM` | 상수 | `date(2026,10,13)` | 정규장 종가 기준 시작 세션 |
| `KRX_REGULAR`, `DAILY_FALLBACK` | 상수 | `str` | `PrevClose.source` 값 |
| `PrevClose` | frozen dataclass | `(price: Decimal, date, source)` | 선택된 전일 종가 |
| `choose_prev_close` | 함수 | `(daily: AdjustedDailyBar\|None, regular: RegularSessionClose\|None) -> PrevClose\|None` | 정규장 봉이 있고 일봉보다 오래되지 않았으면 정규장, 아니면 일봉 (`:88-101`) |
| `generate_no_chase_confirmation` | 함수 | `(ticker, broker, db_client, expires_at) -> TradingSignal\|None` | 필터 본체 (`:104-177`) |

## 데이터 흐름
- **입력**: `generate_no_chase_confirmation` ← `application/signals/news_entry.py:81`. `choose_prev_close` ← `application/replay/prev_close.py:127`. `REGULAR_CLOSE_FROM` ← `scripts/news_signal_poller.py:80`, `prev_close.py:36`, `scripts/eval/replay_parity.py:72`, `scripts/eval/forward_gate.py:41`. 브로커 호가(`Decimal` 원), kr_quant `daily_bars_adjusted`(float, 날짜), `minute_bars`(tz-naive KST).
- **처리**: 호가 `last_price or mid_price`(`:111-112`) → `today = dt.date.today()`(`:117`) → `get_adjusted_daily_bars(today-10 ~ today-1)`(`:118-120`) → `get_regular_session_close(before=today)`(`:126-128`, `DatabaseError` 만 잡아 폴백) → `choose_prev_close`(`:131`) → 폴백이면 경고(전환일 이후)/디버그(`:137-148`) → `move = (현재가 − 전일종가)/전일종가` → `> 0.03` 이면 None(`:151-160`) → TECHNICAL BUY, metadata 에 `prev_close`, `prev_close_date`, `prev_close_source`, `pre_entry_move` 등(`:162-177`).
- **출력/부작용**: `TradingSignal` 또는 None. 로그 `entry_filter: extended, no entry`(리플레이·replay_parity 가 이 이벤트명을 파싱한다, `day_replay.py:52`, `replay_parity.py:454`). DB 쓰기 없음.
- **외부 의존**: `BrokerInterface.get_quote`, `QuantAirflowDBClient.get_adjusted_daily_bars`·`get_regular_session_close`.

## 상태·동시성
모듈 전역 `MAX_PRE_ENTRY_MOVE` 를 리플레이가 바꿔 끼우고 `finally` 에서 되돌린다(`day_replay.py:215`, `:223`, `:250`). 같은 프로세스에서 리플레이와 라이브 판단이 동시에 돌면 안 된다(현재 그런 호출 경로는 없다). 그 밖의 상태 없음.

## 에러 처리
- 정규장 봉 조회의 `DatabaseError` 만 잡아 일봉 폴백으로 돌린다(`:125-130`).
- 호가 조회·일봉 조회 예외는 그대로 올라간다 → 폴러가 `entry filter failed` 로 그 쌍을 버린다(`scripts/news_signal_poller.py:483-485`).
- 현재가가 없거나 0 이하·전일 종가가 없으면 None(진입 없음).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `entry_filter.py:117` | 기준일을 `dt.date.today()`(호스트 로컬 시간대)로 정한다. 리플레이는 time-machine 으로 이 값을 바꾸므로 동작은 맞지만, 라이브 호스트가 KST 가 아니면 자정~09:00 사이 판정이 하루 어긋난다(호스트 시간대 미확인). | `dt.datetime.now(KST).date()` 를 쓴다(time-machine 도 함께 동작). |
| 2 | Low | `entry_filter.py:111-112`, `:151` | 추격 폭을 최종가(또는 중간가)로 재지만 실제 진입은 매도1호가(`auto_trader.py:577`)다. 호가가 벌어진 소형주는 ask 기준으로는 +3% 를 넘는 진입이 나올 수 있다. 사전등록 규칙이 last 기준이라면 의도된 동작이다(미확인). | 메타데이터에 진입 시점 ask 기준 이동폭도 남겨 사후 비교가 가능하게 한다. |
| 3 | Low | `entry_filter.py:118-120` | 일봉 조회 예외는 폴백 없이 쌍을 버린다. 분봉 조회는 "쌍을 버리지 않는다"(`:121-123`)는 원칙인데 일봉은 반대다. 일봉 쪽은 가벼워 실제 위험은 낮다. | 의도라면 docstring 에 명시한다. |

## 테스트
- `tests/unit/application/signals/test_entry_filter.py`(14건): 통과·거부 경계, 상한가 빈 호가, 전일 종가 없음, 오늘 제외, 정규장 기준, 애프터마켓 하락 무시, 폴백, 오래된 정규장 봉, DB 오류 폴백, 전환 전 로그 수준.
- 간접: `tests/unit/application/replay/test_prev_close.py`, `tests/unit/scripts/test_replay_parity.py`(`test_live_and_replay_pick_the_same_no_chase_close_including_stale_minute_bars`).
- 비어 있는 시나리오: `last_price` 0·`mid_price` 만 있는 호가, 일봉 조회 예외.

## 관련
- [`src/daytrade_it/application/signals/news_entry.py`](../../../../../../src/daytrade_it/application/signals/news_entry.py)
- [`src/daytrade_it/application/replay/prev_close.py`](../../../../../../src/daytrade_it/application/replay/prev_close.py)
- [`src/daytrade_it/domain/services/krx_session.py`](../../../../../../src/daytrade_it/domain/services/krx_session.py)
- [`docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json`](../../../../../../docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json)
