# `scripts/news_signal_daemon.sh`

> 기준 커밋 `a5f240c` · 104줄 · 계층: scripts · 실매매 경로: 예

## 역할
뉴스 데몬(`scripts/news_signal_poller.py`)을 크래시 재시작 루프로 감싸는 실행기다. 크론 08:55(`deploy/crontab.simnode:19`)가 띄우고, 15:30 까지 poller 가 죽으면 5초 뒤 다시 띄운다. 비밀값을 `../quant-airflow/.env`·`.env` 에서 읽어 환경 변수로 넘기고, 사전필터·토스 폴링 간격을 켠다. 실행줄의 플래그(`--paper` / `--confirm-real`)가 실매매 여부를 정한다 — 지금은 `--execute --paper` 다(`:100`). `preopen_check.sh` 가 이 실행줄을 grep 해 킬스위치 상태 판정에 쓴다(`scripts/preopen_check.sh:59`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| 진입점 | bash | 인자 없음 | 레포 루트로 `cd`, `flock` 후 재시작 루프 |
| 락 | 파일 | `data/news_signal_daemon.lock` (fd 9) | 래퍼 단일 실행 (`:22-27`) |
| 환경 변수(내보냄) | | `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET`, `ANTHROPIC_API_KEY`, `GPTQ_DATABASE_URL`, `GPTQ_QUANT_AIRFLOW_DB_{USER,PASSWORD,HOST,PORT,DBNAME}`, `GPTQ_KIWOOM_IS_MOCK=false`, `DAYTRADE_NEWS_PREFILTER=1`, `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS=20` | `:29-77` |
| poller 실행줄 | | `uv run python scripts/news_signal_poller.py --stop-at 15:20 --exits-until 15:30 --execute --paper` | `:100` |

## 데이터 흐름
- **입력**: 크론(`deploy/crontab.simnode:19`, 출력은 `data/news_signal_daemon.log` 에 append). `../quant-airflow/.env`(키움·Anthropic·`KR_QUANT_DB`), 레포 `.env`(`GPTQ_DATABASE_URL`). 시각은 호스트 `date`.
- **처리**: 레포 루트 `cd`(`:18`) → `flock -n`(`:23-27`) → 비밀값 export(`:29-31`) → `KR_QUANT_DB` DSN 을 파라미터 확장으로 5개 필드로 분해(`:36-50`) → 필터·폴링 설정(`:57`, `:77`) → `END=오늘 15:30` 까지 poller 실행·5초 대기 반복(`:80-103`).
- **출력/부작용**: 표준출력 로그 줄, 락 파일, poller 의 모든 부작용(장부·판정·STOP 파일·주문).
- **외부 의존**: `flock`, GNU `date -d`, `grep`, `xargs`, `cut`, `tr`, `/home/young/.local/bin/uv`(절대경로).

## 상태·동시성
- `flock` fd 9 는 자식 poller 에게 상속되므로, 래퍼가 죽어도 poller 가 살아 있는 동안 락이 유지된다. poller 자체도 모드별 `InstanceLock` 을 잡는다(`scripts/news_signal_poller.py:587-604`).
- 15:40 크론 `pkill -f 'news_signal_poller.py'`(`deploy/crontab.simnode:20`)가 남은 poller 를 정리한다.

## 에러 처리
- `set -u` 만 쓰고 `-e` 는 쓰지 않는다(재시작 관용, `:2-4`). `cd` 실패만 `exit 1`(`:18`).
- `KR_QUANT_DB` 가 없으면 시작하지 않고 `exit 1`(`:37-40`). 키움·Anthropic 키가 없을 때는 검사하지 않는다(poller 가 `KeyError` 로 죽고 5초마다 재시작).
- poller 가 즉시 끝나는 상황(락 충돌 등)에서도 5초 간격으로 15:30 까지 재시작한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `news_signal_daemon.sh:10-11`, `:16` | 머리 주석의 안전장치 설명이 코드와 다르다. "동시 2종목"이지만 `TradingLimits.max_open_positions = 5`(`src/daytrade_it/application/trading/auto_trader.py:101`), "원장 `data/auto_trader/`"지만 종이매매 장부는 `data/auto_trader_paper/`(`scripts/news_signal_poller.py:118`). 같은 "동시 2종목"이 `deploy/crontab.simnode:16` 에도 있다. | 주석을 현행 값으로 고친다. |
| 2 | Low | `news_signal_daemon.sh:29-31` | `export $(grep … \| xargs)` 는 값에 공백·`#`·`$` 가 있으면 단어 분할로 깨진다(따옴표는 xargs 가 벗긴다). `GPTQ_DATABASE_URL`(`:31`)은 `cut` 이라 따옴표가 남는다. | `set -a; . file; set +a` 방식(CLAUDE.md 전역 규칙의 로더)이나 한 줄씩 `read` 로 읽는다. |
| 3 | Low | `news_signal_daemon.sh:80` | `date -d "15:30"` 은 호스트 시간대 기준이다. 크론 전체가 KST 호스트를 전제하므로 지금은 맞다(호스트 시간대 미확인). | `TZ=Asia/Seoul date -d 15:30 +%s`. |
| 4 | Low | `news_signal_daemon.sh:101` | 재시작 메시지의 `$((REMAIN > 1 ? 5 : 0))초` 는 실제 대기(`sleep 5`, `:102`)와 무관하다. | 메시지를 고정값으로. |

## 테스트
이 스크립트를 직접 다루는 테스트는 없다(`tests/` 에서 `news_signal_daemon` 검색 0건). 실행줄 형식은 `preopen_check.sh:59-66` 이 런타임에 확인한다. 비어 있는 시나리오: DSN 분해(특수문자 비밀번호), 키 누락 시 빠른 재시작 루프.

## 관련
- [`scripts/news_signal_poller.py`](../../../scripts/news_signal_poller.py)
- [`scripts/preopen_check.sh`](../../../scripts/preopen_check.sh)
- [`deploy/crontab.simnode`](../../../deploy/crontab.simnode)
