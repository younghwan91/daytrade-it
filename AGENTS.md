# daytrade-it

토스·DART 뉴스를 LLM 으로 판정해 1주 지정가로 사고 15:00 에 청산하는 데이트레이딩 시스템과, 그 우위를 재는
연구 레포. 2026-09-17 부터 실매매 진입 정지(`data/live_STOP`). 그 뒤 `--paper` 로 판정·종이 장부만 쌓던 데몬은
2026-12-11 부터 크론에서 꺼져 있다(토스가 뉴스 요청을 400 으로 막음 — `deploy/crontab.simnode` 의 PAUSED 줄).
연구 결론("왕복 비용 36.7bp 를 넘는 우위 없음")과 닫힌 가설 목록은 `docs/research/README.md` — 연구 질문이면 먼저 읽는다.
이 파일이 정본이고 `CLAUDE.md` 는 이 파일을 가리키는 심링크다.

## 구조 한눈에 (상세: `ARCHITECTURE.md`)

- 라이브 진입점은 패키지 밖 `scripts/news_signal_poller.py` 다(크론 → `scripts/news_signal_daemon.sh`). Toss 폴링 →
  `AnthropicClient.score_article` → `application/signals/news_entry.build_entry_candidate`(no-chase) →
  `application/trading/auto_trader.AutoTrader.enter` → `interfaces/mcp/tools.execute_trade`(킬스위치·밴드·DART 게이트·
  `RiskManager`) → `KiwoomBroker` 또는 `CorePaperBroker`. 장부는 `data/auto_trader[_paper]/<date>.jsonl`.
- 라이브가 쓰는 코드: `application/{signals,news,trading,replay,research}`, `infrastructure/{brokers,external,persistence}`,
  `tools.execute_trade`, `shared`. FastAPI·`gptq` CLI·`PaperBroker`·`dart_client`·`openai_client`
  는 미국 시스템 유래 골격이다. `application/handlers/backtest.py` 는 nightly·MCP `backtest` 가 쓴다.
- DART 는 라이브에서 폴링하지 않는다. scalp-it 의 `../scalp-it/data/dart.db` 를 진입 게이트로만 읽는다.
- 알려진 결함·개선 목록은 `AUDIT_MASTER.md`. 계층 위반(application → interfaces 전역)은 설계 변경 없이 손대지 않는다.

## 런타임 체크아웃 — 여기서 작업하지 않는다

- IMPORTANT: `~/git/daytrade-it` 는 크론이 도는 런타임이다. 08:45 `scripts/preopen_check.sh`, 08:55
  `scripts/news_signal_daemon.sh`(정지 중), 15:50 `scripts/eval/forward_gate.py`, 18:30 `kqc nightly` 가 이 디렉터리의
  코드와 `data/`(장부·판정·`live_STOP`)를 쓴다. 이 디렉터리는 main 에 두고, 브랜치를 바꾸거나 커밋하지 않는다.
  작업은 워크트리에서 하고, base 는 `origin/develop` 이다(훅이 이 디렉터리의 checkout/switch 를 막는다).
- 워크트리는 `.venv` 를 따로 만든다(`uv sync --extra dev`). main 의 `.venv` 를 심링크하면 editable install 이
  워크트리 `src` 를 가리켜 런타임 데몬이 워크트리 코드로 돈다.
- `~/git/daytrade-it-rlnews`(3c409b6, detached)도 런타임이다. 16:30 크론 `scripts/eval/pipeline/collect_toss_daily.sh`
  가 거기서 돈다(이 스크립트는 main 에 없다). 워크트리 정리 때 지우거나 체크아웃하지 않는다.
- 크론은 `deploy/crontab.simnode` 를 고쳐 커밋한다. `crontab -e` 로 고친 건 07:50 cron-install 이 이 체크아웃의 그 파일로
  덮는다(위 rlnews 16:30 줄만 레포 밖 비관리 줄). 07:50 pull-all 은 현재 브랜치의 업스트림만 당기므로 main 이 아니면 배포가 멈춘다.
- 장중에 크론 데몬과 같은 모드의 poller 를 손으로 띄우지 않는다. 모드별 lock(`data/auto_trader/poller.lock`,
  `--paper` 는 `data/auto_trader_paper/poller.lock`)을 먼저 잡으면 크론 데몬이 그날 내내 쉰다(청산 포함).
  데몬 실행줄은 `--paper` 다. `--paper` 실행도 판정마다 데몬과 같은 Anthropic 크레딧을 쓴다.
- `pkill -f <패턴>` 금지 — simnode 의 다른 에이전트와 ssh 셸까지 죽인다(크론의 15:40 pkill 만 예외).

## 브랜치 (git flow)

- 작업 PR(`feat/`, `fix/`, `docs/`, `chore/`, `research/`)은 `develop` 으로 보내고 squash 병합한다.
- `main` 은 `release/x.y.z`(merge commit 뒤 태그 `vx.y.z`)와 `hotfix/`(뒤에 `main` 을 `develop` 으로 되병합)만 받는다.
- 두 브랜치 모두 ruleset 으로 보호된다("main via PR", "develop via PR", strict 상태 검사). 직접 push 는 거부된다.
- 런타임 체크아웃은 `main` 을 당기므로 `develop` 병합만으로는 크론에 배포되지 않는다.

## 실매매 안전

- 재개 = `data/live_STOP` 삭제 + 데몬 실행줄 `--paper` → `--confirm-real`. `data/eval/forward_gate/latest.md` 가
  `promote=True` 이고 사용자가 명시 승인하기 전에는 제안도 하지 않는다. `live_STOP` 삭제는 훅이 막는다.
- 키움은 scalp-it 과 같은 계좌·현금·appkey·토큰이다. 토큰 revoke/logout 을 부르지 않는다(scalp-it 실주문이 끊긴다, aaeedcb).
  키움 필드·값을 고칠 땐 `krx_quant_core.execution.kiwoom_spec` 과 scalp-it 실주문 어댑터와 먼저 대조한다.
- `risk_gate.py`·`cost_model.py`·`tick_size.py`·`dart_disclosure_db.py`·`shared/runtime_host.py` 는 krx-quant-core 의
  얇은 재수출이다. 로직은 core 에서 고치고, 여기선 `pyproject.toml` 의 `krx-quant-core==` 핀만 올린다.

## 명령 (워크트리 루트, 2026-10-12 확인)

```bash
uv sync --extra dev
uv run pytest tests/unit tests/integration --no-cov -q   # 약 10초, 전부 통과
uv run ruff check src tests && uv run ruff format --check src tests
uv run mypy src            # application·infrastructure·interfaces 는 pyproject 에서 ignore_errors
```

- `tests/e2e/` 는 떠 있는 API 서버가 있어야 한다. 없으면 ConnectError 로 실패하니 판정에 쓰지 않는다.
- pre-commit 은 전역 git 훅이 `uvx pre-commit` 으로 돌린다. detect-secrets 가 DSN 모양 주석을 잡으면 그 줄 끝에
  `# pragma: allowlist secret` 을 붙인다(30846f7).
- 백테스트·리플레이는 simnode 에서만 돈다(`krx_quant_core.runtime.host` 가드).
- DB: 시세는 `KR_QUANT_DB`(`../quant-airflow/.env`), 신호는 `GPTQ_DATABASE_URL`(레포 `.env`, gptquant DB).
  simnode 에 `psql` 이 없다 → `uv run python` + psycopg2.
- numpy 를 여러 프로세스로 돌릴 땐 `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1`.

## 데이터 함정

- IMPORTANT: 2026-09-14 부터 KRX 애프터마켓(16:00~20:00 연속매매, ETF·ETN 제외) 체결이 키움 일봉 →
  `daily_bars`·`daily_bars_adjusted`·`supply_demand.close` 의 종가·고가·저가·거래량과 `minute_bars` 16:00~19:59 봉에
  섞였다. 시가만 정상이다(005930 09-17: 일봉 종가 256,000 vs 정규장 분봉 마지막 252,500). 다음 날 가격제한 기준가 =
  전일 정규장 종가(분봉 09:00 <= ts < 15:33 마지막 봉, 또는 그날 `supply_demand` close/(1+flu_rt/1e4)).
  - 연구 코드는 일봉을 `scripts/eval/krx_session.py`(`regular_daily`)로 읽는다 — 강제: `tests/unit/scripts/test_research_price_gate.py`.
  - 라이브 추격 금지(R17, `application/signals/entry_filter.py`)는 2026-10-13 세션부터 전일 **정규장** 종가
    (`get_regular_session_close`, 경계 정본 `domain/services/krx_session.py`)를 쓴다. 분봉이 없는 종목만 일봉 종가로
    돌아가고 `prev_close_source=daily_fallback` 이 남는다. 09-14~10-12 는 애프터마켓 포함 종가였다 — 리플레이
    (`application/replay/prev_close.py`)는 날짜별로 그날 라이브 기준을 흉내 낸다(`REGULAR_CLOSE_FROM`). 전진 기록은
    새 구간 `data/eval/forward_gate/regular_close/` (사전등록 `frozen/2026-10-13-no-chase-regular-close-amend1.json`).
  - `docs/research/2026-10-05-cross-repo-synthesis.md` 끝의 "정정 (2026-10-08)" 절("일봉은 정상")은 틀렸다 — 인용하지 않는다.
- `earnings.avail_date` 는 제출 마감일이라 정기보고서 17.7% 가 더 늦게 공시됐다(미래 정보) → `get_earnings(known_before=…)`.
  `supply_demand.flu_rt` 는 % × 100, `sector_index` 값은 × 100 정수다(필드 설명: `quant_airflow_db_client.py`).
- `minute_bars.ts` 는 시간대 없는 KST 다. `at time zone` 을 걸면 비교가 어긋난다(이 실수로 위 오염을 오진이라 판정했다).
- `daily_bars.trade_value` 는 백만원 단위다(f09f4c8, volume-entry amend1 — 원으로 읽어 문턱이 꺼진 실행이 무효 처리됐다).
- 비용은 리터럴로 쓰지 않는다. `scripts/eval/costs.py`(core `round_trip_cost` 위임)를 쓴다. 예전 `COST = 0.00215` 는
  스프레드가 빠져 15bp 이상 낙관적이었다.
- 분봉 수집은 scalp-it `cli_intraday --universe-top 1400` 이 한다. 소형주는 분봉이 없어 봉 종가로 폴백된다.
- 데몬은 KRX 휴장일에도 돌아 종이 체결을 남긴다. 게이트·리플레이는 분봉 없는 날을 뺀다.

## 뉴스 LLM 판정 (`infrastructure/external/anthropic_client.py`)

- 모델은 `claude-haiku-5-5` 만. Haiku 4.5 는 쓰지 않는다(4.5 결과는 `data/legacy/`·quant-airflow DB `legacy` 스키마 보관분).
- 프롬프트 캐싱 의무 — 고정 지시문은 `cache_control` 붙은 `system` 으로, 건마다 다른 부분(기사·종목·이력)만 user 로. 지시문을 기사 뒤에 두지 않는다. 걸렸는지는 `usage.cache_read_input_tokens` 로 확인(5.5 최소 접두 512토큰).
  - 알려진 예외(#24): 데몬이 쓰는 운영 v2 프롬프트(`build_prompt`)는 이 규칙을 어긴다 — system 이 약 200자라 512토큰에
    못 미치고 필드 정의가 user 의 기사 뒤에 있어 캐시가 걸리지 않는다. v2 는 측정·운영된 판이라 그 자리에서 고치지 않는다.
    규칙을 지키는 `build_prompt_v5` 가 사전등록(`docs/research/frozen/2026-12-08-prompt-v5-prereg.json`, 정정 `-amend1`)대로 평가·채택되고
    amend1 `live_switch`(replay_parity --paper·종이 데몬 스모크·전진 게이트 amend)와 사용자 승인을 거쳐 데몬이 v5 로 바뀔 때까지 이 예외가 유지된다. 새 판정 코드는 v2 를 본뜨지 않는다.
- Batch API 의무 — 재판정·프롬프트 평가(`scripts/eval/eval_news_prompts.py`)·새 판정기를 동기 `messages.create` 루프로 만들지 않는다.
  공용 헬퍼는 `infrastructure/external/anthropic_batch.run_message_batch`(같은 `request_payload`, 배치 원장으로 재실행 이어받기, create 재시도 없음).
  장중 데몬처럼 지연이 문제면 먼저 묻는다.
- 5.5 는 thinking 기본 켜짐 → `thinking: {type: "disabled"}`, temperature 는 보내지 않는다.
- 참고 구현: quant-airflow `collectors/news_judge.py`(배치 원장, create 재시도 금지), swing-it `src/swing_it/news/judge.py`.

## 연구 절차 (이 레포 관례)

1. 사전등록 `docs/research/frozen/<날짜>-<주제>-prereg.json` 을 결과 전에 커밋한다: `research(prereg): … — 결과 전 고정`.
2. 측정기 `scripts/eval/<주제>.py` + `tests/unit/scripts/test_<주제>.py` 커밋: `feat(eval): … (결과 전 커밋)`.
3. 실행 → `docs/research/<날짜>-<주제>.md` 와 `docs/research/README.md` 색인에 한 줄을 추가한다.
4. `research/<주제>` 브랜치를 `develop` 으로 PR 한다. 연구 스크립트·문서만(새 파일) 담고 실매매 코드는 바꾸지 않는다.

- frozen 의 기존 파일은 고치지 않는다(훅이 막는다, 새 파일은 허용). 구현 버그 정정은 새 파일 `<원본>-amendN.json` 에
  `amends`·`bug`·`invalid_run_seen`(버그 상태 결과를 봤는지)·`verdict_rule` 을 적는다.
- 홀드아웃·`--confirm` 채점은 사용자 승인 없이 돌리지 않는다. 죽은 작업은 정지 지시가 있었는지 확인하기 전엔
  다시 띄우지 않는다(2026-09-22 재실행이 예약된 홀드아웃을 소진했다).
- 결과를 믿기 전에: 결과와 같은 기간의 양으로 만든 표본·순위·필터, 체결 여부로 고른 부분집합이 있는지 본다
  (대시보드 소속 +233bp 등 이 레포에서 4번 반복된 거짓 우위). 스윕 풀 결과는 실매매 풀에서 6번 뒤집혔다 —
  채택 전엔 실매매 코드를 그대로 돌리는 리플레이(`application/replay`, `scripts/eval/replay_parity.py`)로 확인한다.
- 보고·선택은 승률이 아니라 **손익비·기대값**으로 한다(사용자 "승률이 높은 건 중요하지 않아. 난 퀀트야"). 승률이 높은데 손익비 < 1 이면 승자를 일찍 자르는 청산부터 의심한다 — 손절을 좁혀 손익비를 만드는 것은 답이 아니다.
- 비용은 정가로. 수수료 면제·할인·리베이트처럼 관계나 기간에 묶인 조건은 비용 가정에 넣지 않는다. 정가에서 살아남는 전략만 채택한다.
- 브로커 API 동작 가설(파라미터명·체결·트리거 방식)은 문서·로그 추론만으로 실매매 코드에 넣지 않는다 — 실서버 조회 스모크(실주문은 사용자 승인)로 먼저 확인한다. 목 테스트는 파라미터명 오류를 못 잡는다.
- 실험·세대 결과마다 `quant-reviewer` 에이전트를 같이(또는 직후) 띄우고, 거래·사건 재계산은 `haiku-verifier` 10~20개를 한 메시지에서 병렬로. 리뷰의 CRITICAL/MAJOR 를 반영하기 전엔 결론을 보고하지 않는다.
- 한 실험(세대) = 한 세션이 기본. 결정·결과는 `docs/research/<날짜>-<주제>.md`·`docs/research/README.md` 색인에 바로 적고 새 세션은 그 파일에서 출발한다. 컨텍스트가 60%를 넘으면 그 파일을 갱신한 뒤 새 세션을 제안한다.

## 문서

- `docs/research/README.md` — 연구 색인·전진 게이트·데이터 공백·운영 상태. 연구 질문이면 항상 먼저.
- `docs/research/frozen/` — 사전등록 원본. 판정은 여기 적힌 규칙으로만.
- `README.md` `## 구성 요소` · `docs/guide.md` — 컴포넌트가 실제 배선됐는지 볼 때.
- `docs/adr/`, `docs/mcp/README.md` — 구조 결정, MCP 도구.
- `PLAN.md` (85KB) — gpt-quant-v2 → KRX 이전 8단계 기록. 옛 결정의 이유를 찾을 때만.

커밋 메시지는 영어 Conventional Commits(`feat(news): …`, `fix(eval): …`, `docs(research): …`, `research(prereg): …`) 형식을 씁니다.
