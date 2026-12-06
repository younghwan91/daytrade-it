# ADR-007: 환경 변수·상수·장부 행을 타입이 있는 설정과 스키마로 옮긴다

## Status

Accepted (2026-12-07). 동작은 바꾸지 않는 리팩터링이다. 루트 `Settings`
(`shared/config/settings.py`)는 그대로 둔다.

## Context

라이브 경로(크론 → `scripts/news_signal_poller.py` → `AutoTrader` → `execute_trade`)에는
설정이 세 가지 모양으로 흩어져 있다.

1. **환경 변수를 그 자리에서 읽는다.** `os.environ[...]`·`os.environ.get(...)` 가 poller,
   `anthropic_client`, `mention_prefilter`, `mcp_server`, `alembic/env.py` 에 따로 있다.
   파싱 규칙도 제각각이다. `GPTQ_KIWOOM_IS_MOCK` 은 `value.lower() != "false"` 면 모의,
   `DAYTRADE_NEWS_V4_SHADOW`·`DAYTRADE_NEWS_PREFILTER` 는 `strip().lower()` 가
   `{"1","true","yes","on"}` 이면 켬, 프리필터 한도 두 개는 정수가 아니면 기본값으로
   돌아간다. 어떤 변수를 어디서 읽는지는 `ARCHITECTURE.md` §5.4 표로만 알 수 있었고,
   비밀값은 평문 `str` 로 돌아다녔다.
2. **행동을 정하는 숫자가 리터럴이다.** 타임아웃(Anthropic 30초, Toss 상세 15초, git 5초),
   예수금 여유 1.01배, 정규장 시작 09:00, 불타기 이동평균 창 5/20, 장부 조회 14일 등이
   식 안에 그대로 있다.
3. **모듈 경계를 넘는 dict 에 모양이 없다.** `AutoTrader._record(event, **payload)` 가
   쓰는 JSONL 장부 행(이벤트 20종), 뉴스 판정 로그 행(`JudgmentLog.append`), no-chase
   신호 메타데이터가 `dict[str, Any]` 다. 장부는 전진 게이트(15:50 크론)·리플레이·
   대조 스크립트가 읽으므로, 키 하나가 바뀌어도 아무 검사도 실패하지 않는다.

## Decision

### A. 환경 변수 → `shared/config/runtime_env.py`

직접 읽던 변수마다 pydantic-settings 클래스를 둔다. 공통 설정은
`env_file=None`(.env 를 새로 읽지 않는다. 데몬은 셸에서 export 한다),
`extra="ignore"`, `case_sensitive=True`(`os.environ` 처럼 이름을 정확히 맞춘다),
`hide_input_in_errors=True`(누락 오류에 다른 비밀값이 찍히지 않게)다. 필드 alias 는
지금의 변수 이름 그대로이고, 비밀값은 `SecretStr` 다.

| 클래스 | 변수 | 읽는 곳 | 읽는 시점 |
|---|---|---|---|
| `AnthropicEnv` | `ANTHROPIC_API_KEY` | `AnthropicClient.__init__` | 생성 시(인자가 비었을 때만) |
| `OpenAIKeyEnv` | `OPENAI_API_KEY`, `GPTQ_OPENAI_API_KEY` | `mcp_server.main` | 호출 시 |
| `NewsPrefilterEnv` | `DAYTRADE_NEWS_PREFILTER`, `..._MAX_CODES`, `..._INDEX_MIN_CODES` | `prefilter_enabled`·`fanout_max`·`index_fanout_min` | 호출 시(override 가 없을 때만) |
| `NewsShadowEnv` | `DAYTRADE_NEWS_V4_SHADOW` | poller `V4_SHADOW_ENABLED` | import 시 |
| `GptqDatabaseEnv` | `GPTQ_DATABASE_URL`(필수) | poller `_run_locked` | 호출 시, `DatabaseManager` 앞 |
| `KiwoomEnv` | `KIWOOM_APP_KEY`·`KIWOOM_APP_SECRET`(필수), `GPTQ_KIWOOM_IS_MOCK` | poller `_run_locked` | 호출 시, `DatabaseManager` 뒤 |
| `MigrationDatabaseEnv` | `GPTQ_DATABASE_URL`(선택) | `alembic/env.py` | import 시 |

- 호출 시점에 읽던 곳은 함수 안에서 객체를 만든다(모듈 캐시 없음). 테스트가 env 를
  monkeypatch 하고, 데몬도 프로세스마다 한 번 읽으므로 결과가 같다.
- 파싱은 before-validator 로 옛 식을 그대로 옮긴다. pydantic 기본 bool 파싱은 `"on"`
  같은 값을 다르게 다루고 잘못된 값에 예외를 내므로 쓰지 않는다.
  - 스위치: `raw.strip().lower() in {"1","true","yes","on"}`. 빈 문자열은 "꺼짐"
    (설정 안 함과 다르다. 설정 안 하면 모듈 기본값 `PREFILTER_ENABLED`).
  - 한도: `int(raw.strip())`, `ValueError` 면 None → 호출자가 `FANOUT_MAX`·
    `INDEX_FANOUT_MIN` 을 **호출 시점에** 쓴다(모듈 상수를 monkeypatch 해도 따라간다).
  - `GPTQ_KIWOOM_IS_MOCK`: strip 없이 `raw.lower() != "false"`.
  - OpenAI 키: `OPENAI_API_KEY or GPTQ_OPENAI_API_KEY`(빈 문자열이면 다음으로 넘어간다).
- 필수 변수가 없으면 지금처럼 바로 실패한다. 예외는 `KeyError` 에서 pydantic
  `ValidationError` 로 바뀐다. 이 경로에서 `KeyError` 를 잡는 곳은 없다(poller 는
  `run` 의 `finally` 로 락만 풀고 데몬 래퍼가 5초 뒤 재시작한다). DB 를 먼저 읽고
  `DatabaseManager` 를 만든 뒤 키움을 읽는 순서도 그대로다.
- `scripts/eval/*`, `scripts/research/*`, `scripts/spikes/*`, `preopen_check.sh` 의 인라인
  파이썬은 건드리지 않는다.

### B. 리터럴 → 이름 있는 모듈 상수

라이브 경로 모듈의 행동을 정하는 리터럴을 같은 값의 모듈 상수로 바꾼다
(`anthropic_client`, `toss_news_client`, `news_entry`, `auto_trader`, poller).
`entry_filter`·`mention_prefilter`·`tools.execute_trade` 는 이미 이름 있는 상수만 쓴다.

| 모듈 | 상수 (값) |
|---|---|
| `anthropic_client` | `_MESSAGES_URL`, `_ANTHROPIC_VERSION`("2023-06-01"), `_HTTP_TIMEOUT_S`(30.0) |
| `toss_news_client` | `_SUMMARY_FALLBACK_CHARS`(500), `FULL_BODY_MAX_CHARS`(3000, `extract_full_body` 기본값) |
| `news_entry` | `_ARTICLE_TITLE_MAX_CHARS`(200, 신호 메타데이터에 저장되는 제목 길이) |
| `auto_trader` | `_REGULAR_SESSION_OPEN`(09:00), `_CASH_BUFFER`(1.01), `_ADD_ON_MA_FAST`/`_SLOW`(5/20), `_ADD_ON_QUANTITY`(1), `_SHARES_PER_ENTRY`/`_SHARES_AFTER_ADD_ON`(1/2), `_EXPOSURE_MULT`(10), `_GIT_SHA_TIMEOUT_S`(5) |
| poller | `DETAIL_HTTP_TIMEOUT_S`(15), `SESSION_PROBE_CODE`("005930"), `PRIOR_SESSION_LOOKBACK_DAYS`(14, 기동 시 두 조회가 같은 값을 쓴다) |

`TradingLimits` 에는 **필드를 더하지 않는다.** `limits_to_strings` 가 모든 필드를
`baseline` 장부 행에 쓰므로, 필드를 하나 더하면 장부 바이트가 바뀌고 리플레이
(`limits_from_strings`)가 읽는 입력도 바뀐다.

### C. dict 모양의 입출력 → `TypedDict`

`TypedDict` 는 실행 중에는 평범한 dict 라서, 같은 키를 같은 순서로 넣으면 JSONL 이
바이트 단위로 같다. 생산자에만 타입을 붙이고, 라이브 경로에서 읽을 때 검증하지 않는다.

- `application/trading/ledger_schema.py`: 장부 머리(`ts`, `event`, `live`)와 이벤트별
  페이로드 TypedDict, 이벤트 → 페이로드 표 `LEDGER_PAYLOAD_SCHEMAS`.
  `AutoTrader._record(event, payload)` 는 페이로드 TypedDict 를 받는다. 호출부는 예전
  키워드 순서 그대로 생성자를 부른다.
- `application/news/judgment_schema.py`: 판정 행(`JudgedRow`)과 사전필터 건너뜀 행
  (`PrefilterSkippedRow`). `JudgmentLog.append(key, record)` 의 `record` 타입이다.
- `application/signals/entry_filter.NoChaseMetadata`: no-chase 신호 메타데이터.
- 테스트(`tests/unit/application/trading/test_ledger_schema.py`,
  `tests/unit/application/news/test_judgment_schema.py`)는 기존 시나리오가 실제로 쓴
  행을 읽어 `TypeAdapter(...).validate_python(..., strict=True)` 와 이벤트별 키 집합·
  순서를 확인하고, 모든 이벤트가 한 번 이상 나왔는지도 본다. 스키마와 생산자가
  어긋나면 CI 가 실패한다.

## 불변 조건

- 값과 동작이 바뀌지 않는다. 주문·청산·킬스위치·리스크 게이트 경로의 분기와 숫자가
  그대로다.
- 장부·판정 로그 JSONL 이 바이트 단위로 같다(키, 키 순서, 값).
- 환경 변수를 읽는 시점(import 시/호출 시)과 파싱 결과가 같다. `.env` 를 새로 읽지 않는다.
- 새 의존성이 없다(pydantic·pydantic-settings 는 이미 있다).

## 범위 밖

- 루트 `Settings`(`GPTQ_*` 접두사, `.env` 읽기)와 그 레거시 필드 정리.
- krx-quant-core 재수출 모듈(`risk_gate`, `cost_model`, `tick_size`, `dart_disclosure_db`,
  `shared/runtime_host`), 사전등록 연구 상수(`application/research/forward_gate.py` 의
  `ROUND_TRIP_TOLL_BP` 등, `docs/research/frozen/`), `scripts/eval/*`.
- v2 점수식 상수(`ArticleFeatures.score()` 의 0.5·3.0 등)와 프롬프트 문자열. 측정된 규칙
  그 자체라서 이름을 붙여도 얻는 것이 없다.
- 장부를 읽는 쪽(`forward_gate`, `day_replay`, `replay_parity`)에 스키마 검증을 넣는 일.
- 로그 문자열을 자르는 길이(`title[:80]` 등) 같은 출력 꾸밈 숫자.

## Consequences

### Positive

- 라이브 경로가 읽는 환경 변수가 한 파일에 이름·기본값·파싱 규칙과 함께 있다.
- 장부 이벤트가 바뀌면 스키마 테스트가 실패하므로, 장부를 읽는 연구 코드가 조용히
  깨지는 일을 CI 에서 먼저 본다.

### Negative

- 호출할 때마다 settings 객체를 만든다. 프리필터는 판정 쌍마다 세 번 부르지만 하루
  수백 건이라 무시할 만하다.
- 필수 변수 누락 예외가 `KeyError` 에서 `ValidationError` 로 바뀐다(둘 다 프로세스를
  끝낸다).
