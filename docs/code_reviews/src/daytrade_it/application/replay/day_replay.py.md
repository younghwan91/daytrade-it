# `src/daytrade_it/application/replay/day_replay.py`

> 기준 커밋 `a5f240c` · 369줄 · 계층: application · 실매매 경로: 간접

## 역할
지나간 하루를 라이브 트레이더 코드 그대로 다시 돌리는 리플레이 엔진이다. 폴러 루프를 타임라인(30초 manage 틱, 쌍별 판정 시각 `decide_at`, 폴별 진입 시각 `batch_at`)으로 재현하고, time-machine 으로 시계를 각 시점에 고정해 라이브 코드 안의 `datetime.now()`·`date.today()` 가 재생 시각을 보게 한다(`:1-10`). 브로커는 `SimBroker`, 그리고 세 모듈 경로(추격 상한, DART 스냅샷, 킬스위치 파일)만 라이브와 다르다. `scripts/eval/replay_parity.py` 가 라이브 장부와 대조하는 데 쓴다. 실주문은 내지 않지만 라이브 채택 판단(CLAUDE.md "채택 전엔 리플레이로 확인")의 근거라 간접 경로로 본다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ReplayDataError` | 예외 | `RuntimeError` 하위 | 입력 데이터로 충실한 재생 불가 (`:55-56`) |
| `DayConfig` | frozen dataclass | `(limits, max_pre_move, manage_every=30s, exits_until=15:30, enter_on_decide=False)` | 그날 라이브 설정 (`:78-89`) |
| `DEFAULT_MAX_PRE_ENTRY_MOVE` | 상수 | `Decimal("0.03")` | `max_pre_move` 미지정 시 상한 (`:75`) |
| `no_chase_cap` | 함수 | `(DayConfig) -> Decimal` | 설치할 추격 상한 (`:92-94`) |
| `DayResult` | dataclass | ledger, skips, fills, errors, decisions, refusals, cash_rejections, positions, missing_bars, run_dir | 결과 (`:97-118`) |
| `snapshot_dart` | 함수 | `(src, day, dst) -> Path` | `rcept_dt <= day` 공시만 복사한 sqlite (`:121-135`) |
| `dart_snapshot` | 함수 | `(src, day, cache_dir) -> Path` | 내용 해시·날짜별 캐시, 원본이 그날을 못 덮으면 `ReplayDataError` (`:138-163`) |
| `missing_bar_tickers` | 함수 | `(events, broker) -> list[str]` | 분봉 없는 이벤트 종목, 5% 초과 시 예외 (`:166-175`) |
| `replay_day` | 함수 | `(day, events, broker, db_client, stocks, stale_before, config, work_dir, dart_db, clock_holder=None) -> DayResult` | 하루 재생 (`:194-273`) |
| `MAX_MISSING_BARS`, `FIRST_POLL`, `SESSION_CLOSE` | 상수 | `0.05`, `09:00:30`, `15:20` | |

## 데이터 흐름
- **입력**: `replay_day` ← `scripts/eval/replay_parity.py:1183-1193`. 그 밖에 `MAX_MISSING_BARS`, `DayConfig`, `ReplayDataError`, `no_chase_cap` 을 같은 스크립트가 import 한다(`replay_parity.py:58-64`). 이벤트는 `ReplayEvent`(aware KST datetime), DB 클라이언트는 `FrozenPrevCloseDB`, DART 원본은 scalp-it `dart.db`.
- **처리**: 분봉 결측 검사(`:206`) → DART 스냅샷(`:207`) → 호출마다 새 `run_dir`(`:210-213`) → 모듈 전역 3개 저장·치환(`:215`, `:223-225`) → `time_machine.travel(첫 시점, tick=False)` + `capture_logs`(`:226-229`) → `_run`: 타임라인 순회(`:300-368`) — kind 0 은 `trader.manage()`, kind 1 은 `tradable_tickers` → `build_entry_candidate` → 즉시 진입(`enter_on_decide`) 또는 `pending[batch_at]`, kind 2 는 `rank_batch` 후 진입 → 끝에 `report_leftovers` → 전역 복원(`:250`) → 장부·로그에서 결과 구성(`:251-273`).
- **출력/부작용**: `work_dir/<day>-<uuid12>/ledger/<day>.jsonl`, `work_dir/dart_snapshots/<hash>-<YYYYMMDD>.db`(읽기 전용 권한, `:161`). 모듈 전역 `entry_filter.MAX_PRE_ENTRY_MOVE`, `tools._DART_DB_PATH`, `tools._KILL_SWITCH_PATH` 를 일시 치환. `clock_holder["now"]` 설정(`:218-219`).
- **외부 의존**: `time_machine`, `structlog.testing.capture_logs`, `sqlite3`, `SimBroker`, `AutoTrader`, `SignalGenerator`.

## 상태·동시성
- 모듈 전역 3개를 바꿔 끼우므로 같은 프로세스에서 두 `replay_day` 를 병렬로 돌리면 안 된다. 스레드 안전하지 않다.
- 시간 이동은 프로세스 전체에 걸린다(time-machine).
- 같은 `work_dir` 에 여러 번 돌려도 `run_dir` 이 달라 장부가 섞이지 않는다(`:208-213`).

## 에러 처리
- 판정·진입·manage 예외는 잡아서 `logger.exception` 으로 남기고 계속한다(`:303-306`, `:329-332`, `:350-351`, `:366-367`). 이 로그는 `errors` 로 결과에 올라와 parity FAIL 이 된다(`:261`; `replay_parity.py:1225`).
- 입력 결함(DART 원본 지연, 분봉 결측 > 5%)은 `ReplayDataError`.
- 전역 치환은 `finally` 로 복원한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `day_replay.py:129`; krx-quant-core `risk/dart_db.py` `hard_disclosure` | 스냅샷이 `rcept_dt <= day`, 즉 그날 하루 전체 공시를 담는다. `rcept_dt` 는 날짜만 있어, 09:05 에 진입한 쌍이 그날 14:00 에 접수된 중대 공시로 리플레이에서만 거부될 수 있다(장중 미래 정보). 라이브는 그 시각의 dart.db 만 본다. 방향은 보수적이지만 동등성 비교에서 `entry_refused` 차이로 나타난다. | 공시 접수 시각이 있으면 진입 시각 이전만 보이게 하고, 없으면 그날 공시로 생긴 거부를 별도 분류로 표시한다. |
| 2 | Low | `day_replay.py:92-94` | `config.max_pre_move or DEFAULT` 라 `Decimal("0")`(추격 0% 허용) 설정이 3% 로 바뀐다. | `is None` 비교로 바꾼다. |
| 3 | Low | `day_replay.py:75` | `DEFAULT_MAX_PRE_ENTRY_MOVE` 가 `entry_filter.MAX_PRE_ENTRY_MOVE` 와 같은 값을 따로 들고 있다. 라이브 상한이 바뀌면 이쪽은 그대로 남는다. | 모듈 로드 시 `entry_filter.MAX_PRE_ENTRY_MOVE` 를 복사해 둔다. |
| 4 | Low | `day_replay.py:178-191`, `:300-306` | manage 틱이 판정과 독립된 30초 격자로 돈다. 라이브는 판정 중 manage 가 멈춘다(`scripts/news_signal_poller.py:813-846`). 판정이 몰린 구간에서 라이브보다 청산·취소가 이르게 재현될 수 있다. | 이벤트 사이 간격이 30초를 넘으면 그 사이 manage 틱을 생략하는 옵션을 둔다(동등성 검증용). |
| 5 | Low | `day_replay.py:154` | 캐시 키를 만들려고 dart.db 전체를 매 호출 읽어 해시한다. 날짜별 반복 호출에서 I/O 가 크다. | (경로, mtime, 크기) 로 1차 키를 둔다. |

## 테스트
- `tests/unit/application/replay/test_day_replay.py`(17건): 미래 공시 제거, 순위 배치 진입·한도·청산, 재실행 동일성, 삼킨 오류 노출, `enter_on_decide`, 판정별 결과, 거부 집계, 데이터 결함 실패, 상한 설치·복원, 예수금 이중 차감 방지.
- 간접: `tests/unit/scripts/test_replay_parity.py`.
- 비어 있는 시나리오: 그날 진입 이후 접수된 공시(#1), `max_pre_move=0`(#2).

## 관련
- [`scripts/eval/replay_parity.py`](../../../../../../scripts/eval/replay_parity.py)
- [`src/daytrade_it/application/replay/events.py`](../../../../../../src/daytrade_it/application/replay/events.py), [`prev_close.py`](../../../../../../src/daytrade_it/application/replay/prev_close.py)
- [`src/daytrade_it/infrastructure/brokers/sim_broker.py`](../../../../../../src/daytrade_it/infrastructure/brokers/sim_broker.py)
