# daytrade-it 로드맵

> 기준 커밋 `fac5e0e`. 남은 감사 항목([`AUDIT_MASTER.md`](AUDIT_MASTER.md))을 이 커밋의 코드로 다시 확인하고 우선순위를 매긴 목록과
> 구조 개선 방향이다. `path:line` 은 기준 커밋 기준이다. 작업 규칙은 [`AGENTS.md`](AGENTS.md), 구조는 [`ARCHITECTURE.md`](ARCHITECTURE.md).

- **처리됨**: A-01, A-02, A-03, A-04, A-08, A-16, A-17, A-18 (PR #12). A-05 도 같은 PR 의 `ec842c5` 로 해결됐다 —
  `get_order_status` 가 `OrderNotFoundError` 일 때만 주문을 닫고, 일시 오류는 다음 tick 에 다시 본다(`auto_trader.py:925-942`).
- **PR #14 에서 처리 중**: A-19, B-06, B-11, B-12.
- **진행 중**: CI·품질 게이트 #16 (`ci/workflows-and-quality-gates`), 타입 있는 설정·스키마 #28 (`refactor/typed-configs-and-schemas`).

`R-xx` 는 파일별 심층 리뷰([`docs/code_reviews/`](docs/code_reviews/README.md))의 Medium 중 라이브·게이트 경로에 걸려 이 문서로
올린 항목이다. 나머지 심층 리뷰 Medium 은 각 파일 문서에 남는다.

## 1. 남은 감사 항목

### P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성

지금 쌓이는 종이 장부가 `promote=` 판정의 유일한 입력이다. 그 기록을 조용히 끊거나 왜곡하는 경로를 먼저 막는다.

| ID | 등급 | 위치 (main) | 내용 |
|---|---|---|---|
| A-06 | Medium | `src/daytrade_it/infrastructure/external/anthropic_client.py:341-352` | HTTP 429·529·5xx·타임아웃 재시도가 없다(재시도는 `SchemaError` 만, `:377-391`). 연속 10회면 `data/paper_STOP` 이 생겨 종이 기록이 멈춘다 |
| A-07 | Medium | `src/daytrade_it/application/trading/auto_trader.py:491-498`, `scripts/news_signal_poller.py:276-278` | JSONL 한 줄이 깨지면 `_ensure_day` 가 일부 상태만 복원하고(`self._day` 를 파싱 전에 세운다), `JudgmentLog` 는 재시작마다 죽는다 |
| R-01 | Medium | `scripts/preopen_check.sh:60-69` | 08:45 점검이 `data/live_STOP` 만 본다. 종이 데몬이 따르는 `data/paper_STOP`(poller `:115`, 자동 생성 `:401-406`)은 사람이 지울 때까지 남아 며칠씩 기록이 끊길 수 있다 |
| A-12 | Low | `scripts/news_signal_poller.py:397` | `==` 비교라 자동 정지가 프로세스당 한 번만 걸린다 |
| R-02 | Medium | `src/daytrade_it/infrastructure/external/toss_news_client.py:171` | `scrape_news()` 의 피드별 실패가 삼켜져 Toss 전체 장애가 "새 기사 0건"과 구분되지 않는다. 경보가 없다 |
| A-15 | Low | `scripts/preopen_check.sh:108`, `scripts/eval/forward_gate.py:192`, `:108`, `:134` | 프리오픈이 pytest `errors` 를 세지 않는다. 게이트 크론의 `psycopg2.connect` 에 `connect_timeout` 이 없고, 깨진 줄 하나가 게이트 보고 전체를 멈춘다 |
| R-03 | Medium | `scripts/eval/forward_gate.py:103`, `:131` | `data/auto_trader*`·`data/news_judgments*` glob 이 실매매·종이 장부를 합친다. 같은 날짜가 두 디렉터리에 있으면 거래가 두 번 들어간다 |
| A-10 | Low | `src/daytrade_it/application/signals/entry_filter.py:118-120` | 일봉 읽기의 `DatabaseError` 가 전파돼 이미 판정한 쌍이 진입 후보에서 빠진다(분봉 읽기만 보호됨) |
| A-11 | Low | `src/daytrade_it/interfaces/mcp/tools.py:954`, `:1009-1010` | 주문 전 `get_quote`·`get_account`·`get_positions` 오류가 `ValueError` 가 아니라 `entry_unknown` 으로 기록돼 그 종목이 하루 막힌다(`:980` 의 보유 조회만 이미 감쌌다) |
| A-09 | Low | `scripts/news_signal_daemon.sh:29-30` | `grep` 이 빈 결과면 인자 없는 `export` 가 모든 export 변수(키움 키 포함)를 데몬 로그에 찍는다 |

### P2 — 비용·성능·검증 경로

AGENTS.md 는 LLM 재판정·평가에 Batch API 와 프롬프트 캐싱을 의무로 둔다. 판정 지연은 진입 시점을 바꾸므로 리플레이 정합 확인이 앞선다.

| ID | 등급 | 위치 (main) | 내용 |
|---|---|---|---|
| B-02 | Medium | `scripts/eval/eval_news_prompts.py:300-328` | 프롬프트 평가가 동기 `/v1/messages` 를 `asyncio.gather` 로 부른다. Batch 아님 |
| B-03 | Medium | `scripts/eval/build_replay_events.py:141-165` | 리플레이 재판정이 쌍마다 순차 동기 호출이고 `ExternalAPIError` 만 잡아 429(`HTTPStatusError`) 한 번에 전체 실행이 죽는다 |
| R-04 | Medium | `src/daytrade_it/infrastructure/external/anthropic_client.py:217`, `:258-280` | 고정 지시문 대부분이 user 템플릿(기사 뒤)에 있고 `_SYSTEM` 은 약 200자로 Haiku 5.5 최소 캐시 접두(512토큰)에 못 미쳐 캐시가 걸리지 않는다(`:297-299` 주석이 인정). v2 는 평가된 프롬프트라 바꾸려면 새 버전 사전등록·재평가가 필요하다 |
| B-01 | Medium | `scripts/news_signal_poller.py:799` → `auto_trader.py:990-993`, `:962-965` | tick(30초)마다 `get_positions()` 를 부른다. 산 게 없는 날도 하루 약 780회, scalp-it 과 appkey·호출 한도를 공유한다 |
| B-04 | Medium | `scripts/news_signal_poller.py:835-861` | 기사·쌍을 순차로 판정해 첫 폴링 백로그의 모든 진입이 늦고, 그동안 `trader.manage()` 도 돌지 않는다(심층 리뷰 poller #1). `day_replay` 정합 확인이 먼저다 |
| R-05 | Medium | `scripts/eval/replay_parity.py:87`, `:103` | 라이브 장부 경로가 `data/auto_trader` 고정이라 2026-09-17 이후 종이 장부(`data/auto_trader_paper/`)로 리플레이 정합을 확인할 수 없다 |
| B-08 | Medium | `scripts/eval/forward_gate.py:64-76` | 15:50 게이트가 (종목, 날짜)마다 `minute_bars` 를 한 번씩 조회한다. 기록 일수에 비례해 는다 |
| B-05 | Low | `scripts/news_signal_poller.py:565-571` | 중복 확인 전에 기사 본문을 받고 `data/toss_detail/` 에 다시 쓴다 |
| B-09 | Low | `src/daytrade_it/application/signals/entry_filter.py:111` | 추격 금지 판단의 현재가를 느린 DB 조회(`:118-128`) 전에 읽어 15~30초 묵은 호가로 판단할 수 있다 |

### P3 — 위생·문서 드리프트

라이브 동작을 바꾸지 않는다. 기회가 될 때, 또는 아래 구조 작업과 함께 처리한다.

| ID | 등급 | 위치 (main) | 내용 |
|---|---|---|---|
| O-01 | Medium | `.env.example:24-26`, `:52-64`, `:79-81` | OpenAI·Alpaca·Eastern Time 이 남아 있고, `GPTQ_MAX_*`·`GPTQ_MIN_*` 6개는 `TRADING_` 이 빠져 설정에 반영되지 않는다. 라이브 필수 `ANTHROPIC_API_KEY`·`KIWOOM_APP_KEY/SECRET`·`KR_QUANT_DB`·`DAYTRADE_NEWS_PREFILTER*` 가 없다 (§2.8) |
| O-02 | Low | `.gitignore:101-103`, `.github/workflows/ci.yml`, `shared/config/settings.py`·`alembic.ini` 기본 DSN | `.env.*` 패턴이 좁고, `ci.yml` 에 `permissions:` 가 없다(`commit-identity.yml:19` 만 있음) |
| A-13 | Low | `scripts/news_signal_poller.py:215`, `:239` | scalp-it 핀 파일을 제자리에서 다시 써 읽는 쪽이 빈 목록을 볼 수 있다. 임시 파일 + `replace` |
| A-14 | Low | `scripts/news_signal_poller.py:872-873` | 정상 종료 경로가 `db_client.close()` 를 부르지 않는다(조기 종료 `:704-710` 은 부른다) |
| B-10 | Low | `src/daytrade_it/application/trading/auto_trader.py:220-234`, `:517` | `_git_sha()` 가 하루마다 `git rev-parse` 를 띄운다. `functools.cache` |
| B-07 | Low | `src/daytrade_it/application/handlers/__init__.py:53-115` | 백테스트 import 가 깨진 레거시 핸들러 3개를 `_optional_import` 로 함께 시도한다. PR #14 의 B-11 삭제로 닫히는지 병합 후 확인한다 |
| B-13 | Low | `src/daytrade_it/interfaces/mcp/mcp_server.py:553-563`, `:589` | `OPENAI_API_KEY` 가 있으면 MCP 서버가 OpenAI 판정기를 만든다. 판정 모델은 Haiku 5.5 로 한정돼 있다 |
| D-01 | Low | `src/daytrade_it/domain/entities/position.py:142`, `:30-40` | `reduce_position` 전량 청산 시 수량 0 대입이 검증기에 걸린다 |
| D-02 | Low | `src/daytrade_it/domain/entities/signal.py:95`, `domain/value_objects/confidence.py:17` | float `value` 와 `Decimal("0.7")` 비교로 정확히 0.7 에서 False |
| D-03 | Low | `src/daytrade_it/domain/value_objects/ticker.py:30` | `re.match(r"^\d{6}$")` 가 `"005930\n"` 을 받는다. `re.fullmatch` |

## 2. 아키텍처 방향

각 항목: 문제 / 방향 / 선행 조건 / 완료 기준.

### 2.1 `execute_trade` 게이트가 interfaces 계층의 가변 전역이다

- 문제: `auto_trader.py:394-405`, `:582` 가 `interfaces.mcp.tools` 의 `execute_trade`·`MCPToolContext`·`_KILL_SWITCH_PATH`·`_DART_DB_PATH`
  를 가져온다. 경로는 모듈 전역(`tools.py:869`, `:876`)이고 poller(`news_signal_poller.py:741-742`)와 리플레이(`day_replay.py:43`,
  `:215-250`)가 덮어쓴다. 실주문 안전 경로가 import 순서와 전역 복원에 달려 있다.
- 방향: 게이트를 `application/trading/order_gate.py` 의 순수 함수·클래스로 옮기고 킬스위치·DART 경로·밴드를 생성자 인자로 받는다.
  `AutoTrader` 는 게이트를 주입받고, `tools.execute_trade` 는 이를 부르는 얇은 MCP 어댑터가 된다. 리플레이는 전역 대신 자기 게이트를 넘긴다.
- 선행: `refactor/typed-configs-and-schemas` 병합(경로 설정의 자리), simnode 에서 `replay_parity.py` 기준선 확보, `preopen_check.sh:92`
  문자열 단언을 새 위치로 바꿀 계획.
- 완료: `src/daytrade_it/application` 에 `daytrade_it.interfaces` import 가 없고 이를 막는 계층 테스트가 CI 에 있다. 같은 날짜들에서
  `replay_parity.py` 결과가 이전과 같다.

### 2.2 브로커 포트가 infrastructure 에 있다

- 문제: `BrokerInterface`·DTO 가 `infrastructure/brokers/base.py:366` 에 있고 `auto_trader`·`entry_filter`·`news_entry`·`day_replay` 가 이를
  가져온다. `entry_filter.py:47`, `:107` 은 구체 클래스 `QuantAirflowDBClient` 에 묶여 있다(ADR-001 과 다르다).
- 방향: 포트(`BrokerInterface`, 시세 읽기 `MarketDataReader` Protocol)를 `application/ports/` 로 옮기고 `base.py` 는 한 릴리스 동안 재수출만 한다.
- 선행: 2.1(게이트 이동과 같은 파일을 건드린다), CI 게이트.
- 완료: application 이 `infrastructure.*` 를 포트 경유로만 쓰고, 2.1 의 계층 테스트가 `application → infrastructure 구체 모듈` 도 막는다.

### 2.3 점수 규칙이 infrastructure 에 있다

- 문제: v2 점수 규칙(`ArticleFeatures.score`, `SIGNAL_THRESHOLD=0.15`)이 `anthropic_client.py:95-152` 에 있고 `forward_gate.py:42`,
  `news_entry.py:20` 이 거기서 가져온다. 게이트 스크립트가 HTTP 클라이언트 모듈에 의존한다.
- 방향: `domain/services/news_score.py` 로 규칙만 옮긴다(동작 불변). `anthropic_client` 는 호출·파싱만 한다.
- 선행: 없음. 사전등록된 규칙이라 값·식이 한 글자도 바뀌면 안 된다.
- 완료: 고정 입력 집합에 대해 이동 전후 점수가 같다는 골든 테스트, `forward_gate.py` 가 domain 에서 import.

### 2.4 FastAPI·`gptq` CLI 골격 존치 결정

- 문제: README 설치 절차(`README.md:49-67`)가 `uvicorn`·`gptq` 를 안내하지만 CLI 는 문자열만 출력하고(`pyproject.toml:74-75`), API 라우터 본문은 TODO 다.
  라이브·연구 호출자가 없다.
- 방향: 삭제를 기본안으로 둔다(api·cli·websocket·frontend·docker Redis 와 관련 의존성). 남긴다면 장부·게이트 보고를 읽는 읽기 전용 대시보드로 범위를 줄인다.
- 선행: 사용자 결정. PR #14(B-11·B-12) 병합 후 남은 골격을 다시 센다.
- 완료: 결정을 `docs/adr/007-*.md` 에 기록하고 README 설치 절차·구성 요소 표가 그 결정과 맞는다.

### 2.5 프런트엔드↔API 경로 불일치

- 문제: `frontend/src/api/client.ts:1` 은 `/api`, 백엔드는 `/api/v1/...`(`interfaces/api/main.py:366-369`).
- 방향: 2.4 에서 삭제면 `frontend/` 를 지운다. 남기면 `API_BASE='/api/v1'` 로 맞춘다.
- 선행: 2.4.
- 완료: 삭제됐거나, 프런트가 부르는 경로 목록이 FastAPI 라우트와 같은지 확인하는 테스트가 있다.

### 2.6 `docs/mcp` 드리프트

- 문제: `docs/mcp/README.md:27`, `:444-510` 이 `gpt_quant_v2.*` 경로를 쓰고 도구 10개만 적는다(코드는 12개). 도구 파라미터 스키마도
  `from __future__ import annotations` 때문에 모두 `"string"` 으로 광고된다(`tools.py:9`, `:1622-1643`, 심층 리뷰 tools #1).
- 방향: 도구 표를 등록된 도구에서 만들고, 스키마는 `typing.get_type_hints(..., include_extras=True)` 로 읽는다.
- 선행: 없음(2.4 와 독립 — MCP `backtest` 는 nightly 가 쓴다).
- 완료: 문서의 도구 이름 목록 = 등록된 도구 목록을 확인하는 테스트, `gpt_quant_v2` 문자열 0건.

### 2.7 그 밖의 문서 드리프트

- `docs/guide.md:22`(모든 주문이 `RiskManager` 를 거친다 — 청산·불타기는 아니다), `scripts/news_signal_daemon.sh:10`·`deploy/crontab.simnode:16`
  ("동시 2종목" — 코드는 5, `auto_trader.py:112`), poller 독스트링 `news_signal_poller.py:41`("Not in cron" — 크론은 `--paper`),
  `AGENTS.md:119` 가 가리키는 README "What's real vs. still a stub" 절이 없다.
- 방향·완료: 한 문서 PR 로 맞춘다. 크론 파일 주석 변경은 07:50 cron-install 로 배포되므로 실행줄은 건드리지 않는다.

### 2.8 `.env.example` (O-01)

- 방향: 라이브가 실제로 읽는 변수(ARCHITECTURE §5.4)와 `Settings` 필드만 남기고 KST 창으로 바꾼다.
- 선행: `refactor/typed-configs-and-schemas` 병합(필드 이름이 그 브랜치에서 정해진다).
- 완료: `.env.example` 의 모든 키가 `Settings` 필드 또는 직접 읽는 변수 허용 목록에 있고, poller 필수 변수가 모두 있는지 확인하는 테스트.

### 2.9 타입 있는 설정·스키마 (진행 중: `refactor/typed-configs-and-schemas`)

- 완료: 병합 후 CI 녹색. 후속은 2.1(게이트 경로 주입)과 2.8.

### 2.10 CI 게이트 (진행 중: `ci/workflows-and-quality-gates`)

- 완료: main 규칙에 필수 검사로 걸린다. 그 브랜치가 `ci.yml` 의 `permissions: contents: read`(O-02)를 넣지 않았으면 여기서 넣는다.
  2.1~2.3 이 들어오면 계층 테스트를 필수 검사에 더한다.

## 3. 가드레일

- **실매매 재개는 이 로드맵의 항목이 아니다.** 재개 조건은 `data/eval/forward_gate/latest.md` 의 `promote=True` 와 사용자의 명시 승인
  둘 다다(AGENTS.md "실매매 안전"). 이 문서의 어떤 항목을 끝내도 재개 근거가 되지 않으며, 그 전에는 재개를 제안하지 않는다.
- 판정·진입 규칙을 바꾸는 변경(R-04 프롬프트 새 버전, B-04 동시 판정, 2.3 이동의 동작 변화)은 AGENTS.md "연구 절차"를 따른다:
  결과 전 사전등록, `docs/research/frozen/` 기존 파일 불변(정정은 `-amendN.json`), 채택 전 `replay_parity.py` 확인.
- 브로커 동작 가설은 실서버 조회 스모크로 먼저 확인한다(실주문은 사용자 승인). 키움 토큰 revoke/logout 금지.
- krx-quant-core 재수출 모듈의 로직은 core 에서 고친다(A-04 의 근본 원인인 core `PaperBroker` 주문번호·종이 보유 복원 포함).
- 작업은 워크트리에서 한다. 런타임 체크아웃 `~/git/daytrade-it` 와 `~/git/daytrade-it-rlnews` 는 건드리지 않는다.

## 4. 이슈

우선순위가 높고 서로 독립인 작업을 이슈로 열었다. 나머지는 위 목록에 남는다.

| 이슈 | 등급 | 제목 | 로드맵 절 |
|---|---|---|---|
| [#17](https://github.com/younghwan91/daytrade-it/issues/17) | P1 | 종이 기록이 조용히 끊기는 경로 감시: paper_STOP 프리오픈 점검·자동정지 재무장·Toss 전체 장애 경보 | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#18](https://github.com/younghwan91/daytrade-it/issues/18) | P1 | Anthropic 판정 호출에 429/529/5xx·타임아웃 재시도 추가 | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#19](https://github.com/younghwan91/daytrade-it/issues/19) | P1 | 장부·판정 JSONL 깨진 줄에 견디기 (AutoTrader 복원, JudgmentLog, 전진 게이트) | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#20](https://github.com/younghwan91/daytrade-it/issues/20) | P1 | 전진 게이트 입력 고정: 실매매·종이 장부 합침 방지와 DB 연결 타임아웃 | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#21](https://github.com/younghwan91/daytrade-it/issues/21) | P1 | 진입 경로 일시 오류 처리: 일봉 DB 오류·주문 전 브로커 읽기 오류 | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#22](https://github.com/younghwan91/daytrade-it/issues/22) | P1 | 데몬 env 적재가 키움·Anthropic 키를 로그에 찍을 수 있음 | P1 — 종이·라이브 경로 정확성과 전진 게이트 데이터 무결성 |
| [#23](https://github.com/younghwan91/daytrade-it/issues/23) | P2 | LLM 재판정·프롬프트 평가를 Batch API 로 옮기고 배치 헬퍼 추가 | P2 — 비용·성능·검증 경로 |
| [#24](https://github.com/younghwan91/daytrade-it/issues/24) | P2 | 판정 프롬프트 캐싱이 실제로 걸리도록 v5 프롬프트 사전등록·재평가 | P2 — 비용·성능·검증 경로 |
| [#25](https://github.com/younghwan91/daytrade-it/issues/25) | P2 | 종이 장부로 리플레이 정합 확인 가능하게: replay_parity --ledger-dir | P2 — 비용·성능·검증 경로 |
| [#26](https://github.com/younghwan91/daytrade-it/issues/26) | P2 | 데몬·게이트 호출 줄이기: 무보유 날 잔고 조회 생략, 게이트 분봉 일괄 조회, 중복 기사 본문 생략 | P2 — 비용·성능·검증 경로 |
