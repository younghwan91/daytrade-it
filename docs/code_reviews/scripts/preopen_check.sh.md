# `scripts/preopen_check.sh`

> 기준 커밋 `a5f240c` · 299줄 · 계층: scripts · 실매매 경로: 간접

## 역할
매 거래일 08:45 크론(`deploy/crontab.simnode:18`)이 도는 개장 전 점검이다. 실주문 전제(자격증명, 의존성, `execute_trade` 안전장치 상수, 테스트 베이스라인, 키움 실계좌 읽기 조회, 보유 대사, DB·Anthropic 키, DART 게이트 신선도)를 읽기 전용으로 확인하고 FAIL/WARN 을 센다. 주문은 내지 않는다(`:10-12`). 결과는 `data/preopen_check.log` 에 쌓이고 종료코드로만 알린다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| 진입점 | bash | 인자 없음 | 종료코드 0 = FAIL 0, 1 = FAIL ≥ 1 (`:299`) |
| 환경 변수(읽음) | | `GPTQ_KIWOOM_APP_KEY`, `GPTQ_KIWOOM_APP_SECRET`, `GPTQ_KIWOOM_IS_MOCK` | 비어 있으면 `../quant-airflow/.env` 에서 채움 (`:34-40`) |
| 점검 단계 | | 1 자격증명·킬스위치, 2 uv·import, 3 안전장치 상수, 4 pytest, 5 실계좌 조회, 5b 보유 대사, 6 DB·키, 7 dart.db 신선도 | `:43-290` |

## 데이터 흐름
- **입력**: 크론(로그 append). `../quant-airflow/.env`, 레포 `.env`, `scripts/news_signal_daemon.sh` 실행줄(`:59`), `data/live_STOP`, `../scalp-it/data/dart.db`(`tools._DART_DB_PATH`).
- **처리**: 각 단계가 `uv run python - <<PY` 로 짧은 파이썬을 돌리고 첫 줄 `OK`/`WARN` 을 grep 해 집계한다. 킬스위치는 실행줄에 `--paper` 가 있고 `--confirm-real` 이 없으면 의도된 상태로 OK(`:56-69`). 테스트는 `pytest tests -q --no-cov` 의 마지막 줄에서 실패 수를 읽어 알려진 31건과 비교(`:106-118`). 5) `KiwoomBroker.connect/get_account/get_quote/get_positions/disconnect`(`:123-145`). 5b) core `KiwoomBroker(dry_run=True).holdings()` 와 비교, 20초 SIGALRM(`:161-213`). 6) kr_quant 최근 일봉, gptquant 스탠바이 여부(`:238-259`). 7) `DartDisclosureDB.hard_disclosure("005930")`(`:272-284`).
- **출력/부작용**: 표준출력. 키움 토큰 발급·HTTP 클라이언트 종료(`disconnect` 는 로그아웃하지 않는다, `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py:224-235`). pytest 실행에 따른 캐시 파일. DB 읽기 쿼리.
- **외부 의존**: `uv`, `pytest`, `psycopg2`, `kiwoom_client`, krx-quant-core.

## 상태·동시성
상태 없음. 장 전 08:45 에 돌아 08:55 데몬 기동과 겹치지 않는다. 키움 토큰은 scalp-it 과 같은 appkey 를 쓰지만 로그아웃하지 않는다.

## 에러 처리
- `set -uo pipefail`, `-e` 없음. 단계마다 실패를 FAIL/WARN 으로 세고 계속한다.
- 5b 는 어떤 예외도 WARN 으로만(`:207-212`), 20초 타임아웃.
- 5·6·7 의 python 은 타임아웃이 없다(키움 조회가 멈추면 점검 전체가 멈춘다. 5b 만 SIGALRM 이 있다).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `preopen_check.sh:56-69`; `scripts/news_signal_poller.py:390-401`, `:800-802` | 킬스위치 점검이 `data/live_STOP` 만 본다. 지금 데몬은 `--paper` 이고 종이매매는 `data/paper_STOP` 만 따르는데, 이 파일은 판정 10회 연속 실패 시 자동으로 생기고 사람이 지울 때까지 남는다. 있으면 종이 데몬은 뉴스 폴링부터 멈추지만 이 점검은 OK 를 낸다. | 실행줄이 `--paper` 면 `data/paper_STOP` 존재를 FAIL(또는 WARN)로 알린다. |
| 2 | Low | `preopen_check.sh:107-118` | pytest 요약에서 `failed` 만 센다. `N errors`(픽스처·셋업 오류)는 베이스라인 비교에 들어가지 않는다. 수집 단계에서 전부 실패하면 `passed` 가 없어 FAIL 이 되지만, 일부 모듈의 import 오류는 `errors` 로만 나와 놓친다. | `errors` 도 합산하거나 별도 베이스라인을 둔다. |
| 3 | Low | `preopen_check.sh:107` | 런타임 체크아웃에서 매일 전체 `tests`(e2e 포함, 31건은 서버가 없어 항상 실패)를 돌린다. CLAUDE.md 는 e2e 를 판정에 쓰지 말라고 적는다. 알려진 실패 수만 맞추므로 e2e 가 다른 이유로 실패해도 같은 31건 안에 숨는다. | `tests/unit tests/integration` 만 돌리고 베이스라인을 0 으로 둔다. |
| 4 | Low | `preopen_check.sh:123-145`, `:238-259`, `:272-284` | 5·6·7 단계 파이썬에는 시간 제한이 없다. 키움·DB 가 응답하지 않으면 점검이 크론 다음 작업(08:55 데몬)까지 걸릴 수 있다. psycopg2 는 `connect_timeout=5` 만 있다. | `timeout 60 uv run …` 으로 감싼다. |
| 5 | Low | `preopen_check.sh:37` | `export $(grep … \| xargs)` 의 단어 분할 문제는 데몬 래퍼와 같다(`scripts/news_signal_daemon.sh:29`). | 같은 로더로 통일. |

## 테스트
이 스크립트를 다루는 테스트는 없다(`tests/` 에서 `preopen_check` 검색 0건). 비어 있는 시나리오: `paper_STOP` 존재, pytest `errors` 요약, 키움 응답 지연.

## 관련
- [`scripts/news_signal_daemon.sh`](../../../scripts/news_signal_daemon.sh)
- [`src/daytrade_it/interfaces/mcp/tools.py`](../../../src/daytrade_it/interfaces/mcp/tools.py) — `_LIVE_TRADE_QUANTITY`, `_KILL_SWITCH_PATH`, `_DART_DB_PATH`
- [`deploy/crontab.simnode`](../../../deploy/crontab.simnode)
