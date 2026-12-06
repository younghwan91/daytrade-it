# `scripts/news_signal_poller.py`

> 기준 커밋 `a5f240c` · 923줄 · 계층: scripts · 실매매 경로: 예

## 역할
장중 뉴스 데몬 본체다. 토스 뉴스 대시보드를 폴링해 (기사, 태그 종목) 쌍마다 사전필터 → Claude 판정 → 추격 금지 필터 → 합성 BUY 신호를 만들고, `--execute` 면 `AutoTrader` 에 넘긴다. `scripts/news_signal_daemon.sh:100` 이 08:55 크론에서 `--execute --paper --stop-at 15:20 --exits-until 15:30` 으로 띄운다. 모드별 단일 인스턴스 락, 판정 아카이브(`data/news_judgments*/`), 연속 판정 실패 자동 정지, scalp-it 체결 수집 핀 파일 관리도 여기서 한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| CLI | 진입점 | `--once --stop-at HH:MM --exits-until HH:MM --execute --confirm-real --paper` | `build_parser`(`:862-892`), 상호배타 검사 `parse_args`(`:895-905`) |
| `main` | 함수 | `() -> None` | 인자 파싱 후 `asyncio.run(run(...))` (`:908-919`) |
| `run` | async 함수 | `(*, once, stop_at, execute, confirm_real, exits_until, paper)` | 모드별 `InstanceLock` 을 잡고 `_run_locked` (`:577-615`) |
| `process_pair` | async 함수 | `(article, ticker, stock, claude, broker, db_client, gen, db, expires_at, trader, judgments, full_body_text, pending, paper_seen)` | 쌍 하나 판정·신호화 (`:287-523`) |
| `process_article` | async 함수 | `(article, stocks, stale_before, expires_at, **deps)` | 신선도·세션 검사, 본문 상세 조회·보관, 쌍별 `process_pair` (`:539-574`) |
| `enter_batch` | async 함수 | `(trader, pending)` | 한 폴의 후보를 `rank_batch` 순으로 진입 (`:526-536`) |
| `JudgmentLog` | 클래스 | `(directory, day)`; `seen(key)`, `append(key, record)` | 일별 판정 JSONL, 재시작 dedup (`:258-280`) |
| `log_no_chase_basis` | 함수 | `(db_client, today, prior_session)` | 기동 로그 `no_chase_basis=` (replay_parity 가 읽음) (`:624-656`) |
| `session_close_kst`, `kill_switch_active` | 함수 | | 15:20 KST datetime, `data/live_STOP` 판정 |
| 상수 | | `KILL_SWITCH_PATH`, `PAPER_KILL_SWITCH_PATH`, `LEDGER_DIR`, `PAPER_LEDGER_DIR`, `JUDGMENT_DIR*`, `POLLER_LOCK_PATH`, `PAPER_POLLER_LOCK_PATH`, `SCORING_FAILURE_LIMIT=10`, `TICK_PIN_*` | `:106-163`, `:253` |

## 데이터 흐름
- **입력**: `scripts/news_signal_daemon.sh:100`(크론), 손 실행. 테스트(`tests/unit/scripts/test_news_signal_poller.py` 등)가 함수 단위로 부른다. 환경 변수 `GPTQ_DATABASE_URL`, `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET`, `GPTQ_KIWOOM_IS_MOCK`(`:668-673`), `DAYTRADE_NEWS_V4_SHADOW`(`:243`), 사전필터 변수(`mention_prefilter`), `GPTQ_QUANT_AIRFLOW_DB_*`(DB 클라이언트), `ANTHROPIC_API_KEY`(클라이언트). 기사 `published_at` 은 aware datetime, 현재 시각은 `dt.datetime.now(KST)`.
- **처리**:
  1. `run` → `InstanceLock(lock_path).acquire()`, 실패 시 ERROR 로그 후 반환(`:587-604`).
  2. `_run_locked` → 키움 연결(`:669-677`) → kr_quant 종목 마스터·005930 일봉으로 직전 거래일 결정(`:685-704`) → `stale_before`=직전 거래일 15:20, `expires_at`=오늘 15:20(`:705-706`) → `log_no_chase_basis`(`:711`) → 09:00:30 까지 대기(`:716-721`) → 트레이더 생성(종이: `CorePaperBroker` + `tools._KILL_SWITCH_PATH` 를 `data/paper_STOP` 으로 치환, `:724-748`; 실/드라이런: `:749-755`).
  3. 루프(30초, `:767-846`): `trader.manage()` → 보유 종목 핀 연장 → 핀 만료 정리 → 모드별 킬스위치 → 폴링 간격이면 `poll_once` → 기사마다 `process_article` → `enter_batch`.
  4. `process_pair`: 판정 dedup(`:311-313`) → `skip_reason`(사전필터, `:318`)이면 스킵 행 기록 후 반환 → DB(실) 또는 메모리(종이) dedup(`:353-369`) → `claude.score_article`(`:372`) → 실패 카운트·10회 시 STOP 파일 작성(`:381-407`) → 판정 기록(`:443-457`) → 09:05 이전이면 핀 → 강세 아님이면 반환 → 핀 → `build_entry_candidate`(`:480`) → 신호 DB 저장(실) 또는 메모리(종이) → `pending` 에 추가.
- **출력/부작용**:
  - 파일: `data/news_judgments[_paper]/YYYY-MM-DD.jsonl`, `data/toss_detail/YYYY-MM-DD/<article_id>.json`(`:561-563`), 장부(`AutoTrader`), STOP 파일(`data/live_STOP` 또는 `data/paper_STOP`, `:394-401`), 락 파일, scalp-it 핀 파일 `~/git/scalp-it/data/collect_pins_extra.txt`(`:143`, `:206-214`).
  - DB: gptquant `trading_signals` INSERT(실 모드만, `:495-497`), kr_quant 읽기.
  - 네트워크: 토스 목록·상세, Anthropic, 키움(호가·분봉·주문).
  - 전역 상태: `_pinned_codes`, `_pin_day`, `_scoring_failures`(모듈 전역), `tools._KILL_SWITCH_PATH`(종이 모드에서 치환).
- **외부 의존**: `kiwoom_client.KiwoomAPI`, `krx_quant_core.execution.oms.InstanceLock`, `httpx`, `sqlalchemy`, 내부 `AnthropicClient`, `TossNewsClient`, `QuantAirflowDBClient`, `DatabaseManager`.

## 상태·동시성
- 단일 asyncio 루프에서 순차 실행한다. 판정(Claude 호출)·상세 조회·DB 쿼리가 모두 같은 루프를 막으므로 그동안 `trader.manage()` 는 돌지 않는다(`:813-846`).
- 단일 인스턴스: 모드별 `InstanceLock`(레포 루트 고정 경로, `:122-127`), 래퍼의 `flock`(`news_signal_daemon.sh:23-27`).
- 모듈 전역 가변 상태: 핀 딕셔너리, 연속 실패 카운터. 프로세스당 하루 한 번 뜨는 전제.
- `JudgmentLog` 키 집합은 메모리, 파일은 append.

## 에러 처리
- 쌍·기사 단위 예외는 전부 잡고 로그(`:367-369`, `:381-407`, `:440-441`, `:483-485`, `:498-500`, `:522-523`). 루프는 멈추지 않는다.
- `poll_once` 실패는 다음 간격에 재시도(`:815-821`). `trader.manage` 예외도 로그만(`:781-784`).
- 기동 DB 오류는 브로커를 끊고 반환(`:695-704`), 래퍼가 5초 뒤 재시작.
- 판정 10회 연속 실패 시 STOP 파일 작성(자동 해제 없음, 사람이 지워야 함, `:400`).
- `finally` 에서 15:30 이후면 `report_leftovers`, 브로커 끊기, DB 엔진 정리(`:847-854`).
- 타임아웃: 상세 조회 httpx 15초(`:763`), kr_quant statement timeout 30초(`:621`, `:680`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `news_signal_poller.py:813-846` | 뉴스 처리(기사마다 상세 조회 + 쌍마다 Claude 호출 + DB)가 루프를 순차로 막아 그동안 `trader.manage()` 가 돌지 않는다. 진입은 14:30 에 끝나지만(`TradingLimits.entry_end`) 판정은 15:20 까지 계속되므로(`:110`, `:776`) 15:00~15:20 청산·재가격 창에서 뉴스 묶음이 오면 청산 재시도가 그만큼 밀린다. 09:00:30 첫 폴(장전 누적 기사)에도 같은 일이 생긴다. | 판정을 별도 task 로 돌리거나, `entry_end` 이후에는 판정을 기록용으로만 하고 쌍 사이에 `manage()` 를 끼운다. 최소한 `flatten_at` 이후 뉴스 폴링을 멈추는 옵션을 둔다. |
| 2 | Medium | `news_signal_poller.py:106`, `:117-118`, `:128-129`; `interfaces/mcp/tools.py:866` | 락은 레포 루트로 고정했지만(`:120-127`) 킬스위치·장부·판정 경로는 cwd 상대 경로다. 다른 디렉터리에서 `--execute --confirm-real` 로 손 실행하면 `data/live_STOP` 을 못 보고(폴러 `kill_switch_active` 와 `execute_trade` 둘 다) 실주문이 나가며, 장부·baseline 도 엉뚱한 `data/` 에 생긴다. 래퍼는 `cd` 하므로 크론 경로는 안전하다. | 모든 `data/` 경로를 `Path(__file__).resolve().parents[1]` 기준으로 고정한다(`tools._KILL_SWITCH_PATH` 포함). |
| 3 | Medium | `news_signal_poller.py:390-401`, `:800-802` | 종이 모드에서 판정 10회 연속 실패 시 `data/paper_STOP` 을 쓰면 그 뒤로는 뉴스 폴링 자체가 멈추고(`stop_now`), 파일은 사람이 지울 때까지 다음 날에도 남는다. 08:45 점검(`scripts/preopen_check.sh:56-69`)은 `data/live_STOP` 만 보므로, 지금 프로젝트의 병목이라고 적힌 종이 판정 기록(`:795-799`)이 며칠씩 조용히 끊길 수 있다. | `preopen_check.sh` 에 `data/paper_STOP` 점검을 추가하거나, 날짜가 지난 자동 STOP 은 기동 시 경고를 크게 남긴다. |
| 4 | Low | `news_signal_poller.py:685`; `application/signals/entry_filter.py:117` | 거래일을 `dt.date.today()`(호스트 로컬 시간대)로 정한다. 나머지는 전부 `KST` 를 쓴다. 호스트가 KST 가 아니면 `expires_at`·`JudgmentLog` 날짜·직전 거래일이 하루 어긋난다(호스트 시간대 미확인). | `dt.datetime.now(KST).date()` 로 통일한다. |
| 5 | Low | `news_signal_poller.py:788` | 비공개 `trader._own_holdings()` 를 직접 부르고, 조회 실패 시 `None` 을 순회해 `TypeError` 를 경고로 삼킨다. | 공개 메서드로 노출하고 `None` 을 명시 처리한다. |
| 6 | Low | `news_signal_poller.py:557-564` | 상세 조회·보관이 쌍 dedup 보다 먼저라, 재시작 직후(토스 클라이언트의 seen 캐시가 비어 있음) 대시보드의 이미 판정된 기사 전부를 다시 받고 다시 쓴다. 루프 지연(#1)을 키운다. | 쌍이 모두 `judgments.seen` 이면 상세 조회를 건너뛴다. |
| 7 | Low | `news_signal_poller.py:801` | 종이 모드 정지 판정은 `PAPER_KILL_SWITCH_PATH.exists()` 를 직접 부르고, 실 모드는 `stop_file_active` 를 쓴다(`:136`). 지금은 같은 의미지만 `shared/killswitch.py` 가 판정기를 하나로 모은 취지와 어긋난다. | 둘 다 `stop_file_active` 로. |

## 테스트
- `tests/unit/scripts/test_news_signal_poller.py`(13건): `JudgmentLog` dedup, `enter_batch` 순서·실패 내성, 락(중복 실행·경로 고정·모드 분리), `--paper`/`--confirm-real` 배타, 종이 쌍 DB 미사용, STOP 파일 모드 구분, 기동 DB 실패.
- `tests/unit/scripts/test_scoring_failure_guard.py`(14건): 연속 실패 정지, 핀 TTL·만료·일자 초기화.
- `tests/unit/shared/test_killswitch.py`, `tests/unit/scripts/test_replay_parity.py`(기동 로그 형식).
- 비어 있는 시나리오: 판정 지연 중 `manage` 기아(#1), cwd 가 레포 루트가 아닐 때의 킬스위치(#2), `paper_STOP` 잔존 상태의 다음 날 기동(#3).

## 관련
- [`scripts/news_signal_daemon.sh`](../../../scripts/news_signal_daemon.sh)
- [`src/daytrade_it/application/trading/auto_trader.py`](../../../src/daytrade_it/application/trading/auto_trader.py)
- [`src/daytrade_it/application/signals/news_entry.py`](../../../src/daytrade_it/application/signals/news_entry.py)
- [`src/daytrade_it/application/news/mention_prefilter.py`](../../../src/daytrade_it/application/news/mention_prefilter.py)
- [`deploy/crontab.simnode`](../../../deploy/crontab.simnode)
