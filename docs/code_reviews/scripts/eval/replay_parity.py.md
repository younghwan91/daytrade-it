# `scripts/eval/replay_parity.py`

> 기준 커밋 `a5f240c` · 1301줄 · 계층: scripts · 실매매 경로: 간접

## 역할
라이브 날짜를 `application/replay/day_replay.replay_day` 로 다시 돌리고 라이브 장부·데몬 로그와 비교하는 동등성(parity) 게이트다(`:1-43`). 판정 쌍마다 결과가 다른 것, 종목별 진입·불타기·청산 수량 차이, 체결가 ±0.5% 초과, 청산 시각 30초 초과 차이를 나열하고 원인을 `intra_minute_price`/`data_vintage`/`knock_on`/`other` 로 분류한다. `other` 가 없고 리플레이 오류가 없으면 PASS. 전일 종가 동결(`data/eval/prev_close/`), 그날 라이브 한도(장부 `baseline.limits` 또는 `LIVE_CONFIGS`)도 여기서 정한다. simnode 전용(`require_backtest_host`, `:1150`). CLAUDE.md 는 "채택 전엔 리플레이로 확인"을 요구하므로 채택 판단의 간접 경로다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| CLI | 진입점 | `--days D1,D2 --dart PATH --live-log PATH --work-root PATH` | `main` (`:1149-1297`), 종료코드 0/1 |
| `live_day_config` | 함수 | `(day, ledger) -> (DayConfig, cash\|None)` | 장부 baseline 한도·예수금 우선, 표 폴백, 둘 다 없으면 `ReplayDataError` (`:139-163`) |
| `frozen_prev_closes` | 함수 | `(codes, day, out_dir, fetch_bars, fetch_daily, fetch_base) -> FrozenPrevCloses` | 동결 파일 로드 또는 생성 (`:353-404`) |
| `prepare_day` | 함수 | `(day, events, cash=None) -> (bars, frozen, SimBroker, stale_before)` | (`:1112-1141`) |
| `load_session_bars` | 함수 | `(codes, day) -> dict[code, list[MinuteBar]]` | 컬럼 형식 확인 후 하루 분봉 (`:204-233`) |
| `prior_regular_bars`, `daily_adjusted_last`, `regular_base_prices` | 함수 | | 동결 입력 쿼리 (`:236-290`) |
| `last_regular_closes`, `last_aftermarket_closes`, `vintage_flags` | 함수 | | 동결 계산 (`:293-345`) |
| `check_no_chase_basis` | 함수 | `(rows, day)` | 라이브 로그의 R17 기준이 전환일과 맞는지 (`:459-483`) |
| `live_decisions`, `match_decisions`, `match_summary` | 함수 | | 라이브 로그 → 판정 결과, 리플레이와 짝 (`:486-580`) |
| `divergences`, `fill_rule_divergences`, `exit_divergences` | 함수 | | 차이 분류 (`:737-1091`) |
| `summarize`, `fill_deviations`, `check_prev_close_coverage`, `load_live_ledger` | 함수 | | 보조 |
| 상수 | | `EVENTS`, `LIVE_LEDGER=data/auto_trader`, `DART=../scalp-it/data/dart.db`, `WORK`, `PREV_CLOSE`, `LIVE_LOG=data/eval/news_signal_daemon_trader_0915.log`, `MAX_FILL_DEV=0.005`, `VINTAGE_TOL=0.001`, `LIVE_CONFIGS` | `:86-131` |

## 데이터 흐름
- **입력**: 손 실행(simnode). 환경 변수 `KR_QUANT_DB`(→ `GPTQ_QUANT_AIRFLOW_DB_*` 파생, `:173-184`). 파일: `data/eval/replay_events/<day>.jsonl`(`scripts/eval/build_replay_events.py` 생성), `data/auto_trader/<day>.jsonl`, 데몬 JSON 로그 사본, dart.db. kr_quant `minute_bars`(tz-naive KST 를 쿼리로 확인, `:209-215`), `daily_bars_adjusted`, `supply_demand`(`flu_rt` ×100).
- **처리**: 날짜마다 `live_day_config` → `check_no_chase_basis` → `prepare_day`(분봉·동결·커버리지·SimBroker, 가격제한 기준가 = 정규장 종가 R18) → `replay_day(FrozenPrevCloseDB)` → 중복 데몬 주문 제외(`first_daemon`) → 요약·체결 편차 → 라이브 로그 판정 복원·짝 → `divergences` + `fill_rule_divergences` + `exit_divergences` → PASS/FAIL 출력, `run_dir/result.json` 기록(`:1167-1296`).
- **출력/부작용**: 표준출력, `data/eval/prev_close/<day>.json`(최초 1회 동결), `data/eval/replay_work/<day>-<uuid>/`(장부·`result.json`), dart 스냅샷 캐시. 환경 변수 setdefault. DB 읽기만.
- **외부 의존**: `psycopg2`, `krx_quant_core.market.ticks.tick_size`, `SimBroker`, `QuantAirflowDBClient`, `require_backtest_host`.

## 상태·동시성
단일 프로세스·순차. `day_replay` 가 모듈 전역을 바꿔 끼우므로 병렬 실행하지 않는다. 동결 파일은 한 번 만들면 다시 쓰지 않는다(재현성).

## 에러 처리
- 날짜 단위로 `ReplayDataError` 만 잡아 그날 FAIL 로 처리하고 다음 날로 넘어간다(`:1172-1197`). 그 밖의 예외(파일 없음, `ValueError` 등)는 전체 실행을 끝낸다.
- 동결 파일에 이벤트 종목이 빠졌으면 `ValueError`(`:374-376`, `ReplayDataError` 가 아님).
- 로그 줄 JSON 파싱 실패는 건너뛴다(`:1162-1166`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `replay_parity.py:87`, `:1144-1146`, `:1170` | 라이브 장부 경로가 `data/auto_trader` 로 고정이고 CLI 로 바꿀 수 없다. 2026-09-17 부터 데몬 장부는 `data/auto_trader_paper/` 라, 종이매매 기간(전진 게이트가 쓰는 유일한 최근 기록)은 코드를 고치지 않으면 동등성을 확인할 수 없다. 기본 `LIVE_LOG`(`:103`)도 09-15 사본 하나다. CLAUDE.md 가 요구하는 "채택 전 리플레이 확인"이 현재 운영 모드에서 막혀 있다. | `--ledger-dir` 옵션을 추가하고, 종이 장부면 `CorePaperBroker` 체결 규칙과 `SimBroker` 규칙 차이를 분류에 반영한다. |
| 2 | Low | `replay_parity.py:374-376` | 동결 파일 종목 누락을 `ValueError` 로 낸다. `main` 은 `ReplayDataError` 만 잡으므로(`:1194`) 한 날짜의 동결 결함이 나머지 날짜 실행까지 끝낸다. 바로 아래 `daily` 누락은 `ReplayDataError` 로 바꿨다(`:377-380`, 커밋 021d61a). | `ReplayDataError` 로 통일한다. |
| 3 | Low | `replay_parity.py:1125`, `:1140`; `application/replay/prev_close.py:146` | `prepare_day` 가 커버리지 검사 전에 `frozen.prev_session` 을 쓰므로, `closes` 가 빈 날은 `ValueError`(빈 `max`)로 전체 실행이 끝난다. | 커버리지 검사를 먼저 하거나 빈 경우 `ReplayDataError`. |
| 4 | Low | `replay_parity.py:216-220`, `:232` | 하루 분봉을 00:00~24:00 전부 읽어 16:00~19:59 애프터마켓 봉도 `SimBroker` 와 분류 함수에 들어간다. 타임라인이 15:30 에 끝나고(`day_replay.py:184`) 분류 함수들은 판정·청산 시각 이전 봉만 보므로 현재 결과에는 영향이 없다(`_sim_quote`, `vwap_exit_hit`). `check_session_hours` 는 08:00 이전만 막는다. | 쿼리를 `ts::time < REGULAR_END` 로 좁혀 미래 사용처의 오염을 막는다. |
| 5 | Low | `replay_parity.py:265` | `Decimal(close)` 에 psycopg2 가 준 float 이 들어가면 이진 전개가 그대로 들어간다. 이후 정수로 반올림하므로 결과 차이는 없다. | `Decimal(str(close))`. |

## 테스트
- `tests/unit/scripts/test_replay_parity.py`(48건): 라이브 판정 복원·중복 데몬 병합, 짝 맞추기, 틱 반올림, 각 분류 규칙(intra/vintage/knock_on/add_on/exit_qty/exit_time/sell_fill/fill_rule), 분봉 KST 변환·08:00 가드, 동결 생성·재사용·거부, 기준 전환일 검사, 한도 출처(장부/표/실패), simnode 외 실행 거부, 라이브·리플레이의 같은 전일 종가 선택.
- 비어 있는 시나리오: 종이 장부 입력(#1), 동결 종목 누락 시 다음 날짜 계속(#2), 전 종목 결측일(#3).

## 관련
- [`src/daytrade_it/application/replay/day_replay.py`](../../../../src/daytrade_it/application/replay/day_replay.py), [`prev_close.py`](../../../../src/daytrade_it/application/replay/prev_close.py), [`events.py`](../../../../src/daytrade_it/application/replay/events.py)
- [`scripts/eval/build_replay_events.py`](../../../../scripts/eval/build_replay_events.py)
- [`src/daytrade_it/infrastructure/brokers/sim_broker.py`](../../../../src/daytrade_it/infrastructure/brokers/sim_broker.py)
- [`src/daytrade_it/domain/services/krx_session.py`](../../../../src/daytrade_it/domain/services/krx_session.py)
