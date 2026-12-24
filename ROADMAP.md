# daytrade-it 로드맵

> 남은 감사 항목([`AUDIT_MASTER.md`](AUDIT_MASTER.md) "처리 현황")의 우선순위와 구조 개선 방향이다. `path:line` 은 커밋 `fac5e0e`
> 기준이다. 작업 규칙은 [`AGENTS.md`](AGENTS.md), 구조는 [`ARCHITECTURE.md`](ARCHITECTURE.md).

`R-xx` 는 파일별 심층 리뷰([`docs/code_reviews/`](docs/code_reviews/README.md))의 Medium 중 라이브·게이트 경로에 걸려 이 문서로
올린 항목이다. 나머지 심층 리뷰 Medium 은 각 파일 문서에 남는다.

## 1. 남은 감사 항목

| ID | 등급 | 내용 | 막고 있는 것 |
|---|---|---|---|
| B-04 | Medium | 기사·쌍을 순차로 판정해 첫 폴링 백로그의 모든 진입이 늦고, 그동안 `trader.manage()` 도 돌지 않는다 | 진입 시점이 바뀌므로 `day_replay` 정합 확인이 먼저다 |
| R-04 | Medium | 운영 v2 프롬프트는 고정 지시문이 기사 뒤에 있어 캐시가 걸리지 않는다 | 캐시되는 v5 는 평가에서 기각됐다(2026-12-10). 새 버전 사전등록·재평가가 필요하다 |
| B-09 | Low | 추격 금지 판단의 현재가를 느린 DB 조회 전에 읽어 15~30초 묵은 호가로 판단할 수 있다 | 판정 시점이 바뀌므로 정합 확인이 먼저다 |
| B-10 | Low | `_git_sha()` 가 하루마다 `git rev-parse` 를 띄운다 | — |
| B-13 | Low | `OPENAI_API_KEY` 가 있으면 MCP 서버가 OpenAI 클라이언트를 만든다 | 2.4 의 결정 |
| D-01 | Low | `Position.reduce_position` 전량 청산 시 수량 0 대입이 검증기에 걸린다 | 호출자가 없다 |

## 2. 아키텍처 방향

각 항목: 문제 / 방향 / 선행 조건 / 완료 기준.

### 2.1 `execute_trade` 게이트가 interfaces 계층의 가변 전역이다

- 문제: `auto_trader.py:394-405`, `:582` 가 `interfaces.mcp.tools` 의 `execute_trade`·`MCPToolContext`·`_KILL_SWITCH_PATH`·`_DART_DB_PATH`
  를 가져온다. 경로는 모듈 전역(`tools.py:869`, `:876`)이고 poller(`news_signal_poller.py:741-742`)와 리플레이(`day_replay.py:43`,
  `:215-250`)가 덮어쓴다. 실주문 안전 경로가 import 순서와 전역 복원에 달려 있다.
- 방향: 게이트를 `application/trading/order_gate.py` 의 순수 함수·클래스로 옮기고 킬스위치·DART 경로·밴드를 생성자 인자로 받는다.
  `AutoTrader` 는 게이트를 주입받고, `tools.execute_trade` 는 이를 부르는 얇은 MCP 어댑터가 된다. 리플레이는 전역 대신 자기 게이트를 넘긴다.
- 선행: simnode 에서 `replay_parity.py` 기준선 확보, `preopen_check.sh:92`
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

## 3. 가드레일

- **실매매 재개는 이 로드맵의 항목이 아니다.** 재개 조건은 `data/eval/forward_gate/latest.md` 의 `promote=True` 와 사용자의 명시 승인
  둘 다다(AGENTS.md "실매매 안전"). 이 문서의 어떤 항목을 끝내도 재개 근거가 되지 않으며, 그 전에는 재개를 제안하지 않는다.
- 판정·진입 규칙을 바꾸는 변경(R-04 프롬프트 새 버전, B-04 동시 판정, 2.3 이동의 동작 변화)은 AGENTS.md "연구 절차"를 따른다:
  결과 전 사전등록, `docs/research/frozen/` 기존 파일 불변(정정은 `-amendN.json`), 채택 전 `replay_parity.py` 확인.
- 브로커 동작 가설은 실서버 조회 스모크로 먼저 확인한다(실주문은 사용자 승인). 키움 토큰 revoke/logout 금지.
- krx-quant-core 재수출 모듈의 로직은 core 에서 고친다(A-04 의 근본 원인인 core `PaperBroker` 주문번호·종이 보유 복원 포함).
- 작업은 워크트리에서 한다. 런타임 체크아웃 `~/git/daytrade-it` 와 `~/git/daytrade-it-rlnews` 는 건드리지 않는다.
