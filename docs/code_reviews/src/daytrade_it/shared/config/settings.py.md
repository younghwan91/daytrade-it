# `src/daytrade_it/shared/config/settings.py`

> 기준 커밋 `a5f240c` · 881줄 · 계층: shared · 실매매 경로: 간접

## 역할
pydantic-settings 기반 설정 모듈이다. 영역별 `BaseSettings` 11개(각자 `GPTQ_…` 접두사)를 최상위 `Settings` 가 `default_factory` 로 묶고, `lru_cache` 싱글턴 `get_settings()` 로 제공한다(`settings.py:76-881`). gpt-quant-v2 에서 왔고(`:2`, `app_name` 기본값 `"GPT Quant v2"` `:760`), KRX 이전 때 `KrxNewsSettings`(`:219-282`)·`QuantAirflowDBSettings`(`:285-343`)·키움 필드(`:478-497`)가 추가됐다. 데몬 경로에서 실제로 읽히는 것은 `krx_news`(Toss/DART 폴링 주기·서킷)와 `quant_airflow_db`(시세 DB 접속)다. 데몬은 `GPTQ_DATABASE_URL`·`GPTQ_KIWOOM_IS_MOCK`·`KIWOOM_APP_KEY` 를 이 모듈을 거치지 않고 `os.environ` 에서 직접 읽는다(`scripts/news_signal_poller.py:668-672`).

## 공개 API

### 열거형·함수
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Environment` | StrEnum | `dev`/`test`/`prod` (`:46-51`) | |
| `LogFormat` | StrEnum | `json`/`text`/`console` (`:54-59`) | |
| `BrokerType` | StrEnum | `paper`/`alpaca`/`ibkr`/`kiwoom` (`:62-68`) | |
| `Settings` | BaseSettings | `Settings(**overrides)` (`:715-815`) | 최상위. `env_file=".env"`, `env_nested_delimiter="__"`, `case_sensitive=False`, `extra="ignore"` (`:746-753`) |
| `Settings.is_production`/`is_development`/`is_testing` | property | `-> bool` (`:778-791`) | |
| `Settings.validate_api_keys` | method | `-> dict[str, bool]` (`:793-804`) | `openai`·`dart`·`quant_airflow_db` 설정 여부 |
| `Settings.get_missing_api_keys` | method | `-> list[str]` (`:806-815`) | |
| `get_settings` | function | `() -> Settings`, `@lru_cache(maxsize=1)` (`:823-845`) | 프로세스 싱글턴 |
| `get_settings_for_env` | function | `(env: Environment \| str) -> Settings` (`:848-867`) | 캐시 없이 새로 생성 |
| `clear_settings_cache` | function | `() -> None` (`:870-881`) | `get_settings.cache_clear()` |

### 설정 필드 (환경 변수명 · 타입 · 기본값)
환경 변수명은 각 하위 클래스의 `env_prefix` + 필드명(대문자)이다. 하위 클래스는 `default_factory` 로 만들어지며 **프로세스 환경 변수만** 읽는다(아래 심층 리뷰 #1). 최상위 `Settings` 를 통한 대안 표기는 `GPTQ_<필드>__<하위필드>`(예: `GPTQ_DATABASE__URL`)이며 이것만 `.env` 파일에서도 읽힌다. 비밀값 기본값은 표기하지 않는다(`…`).

| 소속 (`env_prefix`) | 필드 | 환경 변수 | 타입 | 기본값 | 제약 | 위치 |
|---|---|---|---|---|---|---|
| `Settings` (`GPTQ_`) | `env` | `GPTQ_ENV` | `Environment` | `dev` | | `:756` |
| `Settings` | `app_name` | `GPTQ_APP_NAME` | `str` | `"GPT Quant v2"` | | `:760` |
| `DatabaseSettings` (`GPTQ_DATABASE_`) | `url` | `GPTQ_DATABASE_URL` | `PostgresDsn` | `postgresql+asyncpg://gptquant:…@localhost:5432/gptquant` | `postgresql://` → `postgresql+asyncpg://` 치환 (`:120-126`) | `:93` |
| 〃 | `echo` | `GPTQ_DATABASE_ECHO` | `bool` | `False` | | `:97` |
| 〃 | `pool_size` | `GPTQ_DATABASE_POOL_SIZE` | `int` | `5` | 1–100 | `:101` |
| 〃 | `pool_overflow` | `GPTQ_DATABASE_POOL_OVERFLOW` | `int` | `10` | 0–50 | `:107` |
| 〃 | `pool_timeout` | `GPTQ_DATABASE_POOL_TIMEOUT` | `int` (초) | `30` | 5–300 | `:113` |
| `RedisSettings` (`GPTQ_REDIS_`) | `url` | `GPTQ_REDIS_URL` | `RedisDsn` | `redis://localhost:6379/0` | | `:145` |
| 〃 | `max_connections` | `GPTQ_REDIS_MAX_CONNECTIONS` | `int` | `10` | 1–100 | `:149` |
| 〃 | `socket_timeout` | `GPTQ_REDIS_SOCKET_TIMEOUT` | `float` (초) | `5.0` | 0.1–60 | `:155` |
| 〃 | `socket_connect_timeout` | `GPTQ_REDIS_SOCKET_CONNECT_TIMEOUT` | `float` (초) | `5.0` | 0.1–60 | `:161` |
| `OpenAISettings` (`GPTQ_OPENAI_`) | `api_key` | `GPTQ_OPENAI_API_KEY` | `SecretStr` | 빈 문자열 | | `:186` |
| 〃 | `model` | `GPTQ_OPENAI_MODEL` | `str` | `"gpt-4o-mini"` | | `:190` |
| 〃 | `temperature` | `GPTQ_OPENAI_TEMPERATURE` | `float` | `0.1` | 0–2 | `:194` |
| 〃 | `max_tokens` | `GPTQ_OPENAI_MAX_TOKENS` | `int` | `1024` | 1–128000 | `:200` |
| 〃 | `timeout` | `GPTQ_OPENAI_TIMEOUT` | `float` (초) | `60.0` | 1–600 | `:206` |
| `KrxNewsSettings` (`GPTQ_KRX_NEWS_`) | `dart_api_key` | `GPTQ_KRX_NEWS_DART_API_KEY` | `SecretStr` | 빈 문자열 | | `:250` |
| 〃 | `toss_poll_interval_seconds` | `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS` | `float` (초) | `180.0` | 10–3600 | `:254` |
| 〃 | `dart_poll_interval_seconds` | `GPTQ_KRX_NEWS_DART_POLL_INTERVAL_SECONDS` | `float` (초) | `300.0` | 10–3600 | `:260` |
| 〃 | `toss_failure_threshold` | `GPTQ_KRX_NEWS_TOSS_FAILURE_THRESHOLD` | `int` | `3` | 1–20 | `:266` |
| 〃 | `circuit_reset_seconds` | `GPTQ_KRX_NEWS_CIRCUIT_RESET_SECONDS` | `float` (초) | `600.0` | 10–86400 | `:272` |
| `QuantAirflowDBSettings` (`GPTQ_QUANT_AIRFLOW_DB_`) | `host` | `GPTQ_QUANT_AIRFLOW_DB_HOST` | `str` | `"localhost"` | | `:311` |
| 〃 | `port` | `GPTQ_QUANT_AIRFLOW_DB_PORT` | `int` | `5432` | 1–65535 | `:315` |
| 〃 | `dbname` | `GPTQ_QUANT_AIRFLOW_DB_DBNAME` | `str` | `"kr_quant"` | | `:321` |
| 〃 | `user` | `GPTQ_QUANT_AIRFLOW_DB_USER` | `str` | `"kr_quant"` | | `:325` |
| 〃 | `password` | `GPTQ_QUANT_AIRFLOW_DB_PASSWORD` | `SecretStr` | 빈 문자열 | | `:329` |
| 〃 | `connect_timeout` | `GPTQ_QUANT_AIRFLOW_DB_CONNECT_TIMEOUT` | `float` (초) | `5.0` | 1–60 | `:333` |
| `TradingSettings` (`GPTQ_TRADING_`) | `window_start` | `GPTQ_TRADING_WINDOW_START` | `time` (KST, `HH:MM`) | `09:00` | `:410-423` 파서 | `:368` |
| 〃 | `window_end` | `GPTQ_TRADING_WINDOW_END` | `time` (KST) | `15:30` | `> window_start` (`:425-430`) | `:372` |
| 〃 | `max_position_size` | `GPTQ_TRADING_MAX_POSITION_SIZE` | `float` ("dollars") | `10000.0` | ≥0 | `:376` |
| 〃 | `min_risk_reward` | `GPTQ_TRADING_MIN_RISK_REWARD` | `float` | `1.5` | ≥0 | `:381` |
| 〃 | `max_daily_loss` | `GPTQ_TRADING_MAX_DAILY_LOSS` | `float` ("dollars") | `1000.0` | ≥0 | `:386` |
| 〃 | `position_risk_percent` | `GPTQ_TRADING_POSITION_RISK_PERCENT` | `float` (%) | `1.0` | 0–100 | `:391` |
| 〃 | `min_signal_confidence` | `GPTQ_TRADING_MIN_SIGNAL_CONFIDENCE` | `float` | `0.7` | 0–1 | `:397` |
| 〃 | `min_sentiment_score` | `GPTQ_TRADING_MIN_SENTIMENT_SCORE` | `float` | `0.5` | 0–1 | `:403` |
| `BrokerSettings` (`GPTQ_`) | `type` | `GPTQ_BROKER_TYPE` (alias, 접두사 무시) | `BrokerType` | `paper` | | `:453-465` |
| 〃 | `alpaca_api_key` | `GPTQ_ALPACA_API_KEY` | `SecretStr \| None` | `None` | `type=alpaca` 이면 필수 (`:507-515`) | `:466` |
| 〃 | `alpaca_secret_key` | `GPTQ_ALPACA_SECRET_KEY` | `SecretStr \| None` | `None` | 〃 | `:470` |
| 〃 | `alpaca_base_url` | `GPTQ_ALPACA_BASE_URL` | `str` | `"https://paper-api.alpaca.markets"` | http(s) 시작, 끝 `/` 제거 (`:499-505`) | `:474` |
| 〃 | `kiwoom_app_key` | `GPTQ_KIWOOM_APP_KEY` | `SecretStr \| None` | `None` | `type=kiwoom` 이면 필수 (`:517-525`) | `:478` |
| 〃 | `kiwoom_app_secret` | `GPTQ_KIWOOM_APP_SECRET` | `SecretStr \| None` | `None` | 〃 | `:482` |
| 〃 | `kiwoom_account_no` | `GPTQ_KIWOOM_ACCOUNT_NO` | `str \| None` | `None` | 보고용 | `:486` |
| 〃 | `kiwoom_is_mock` | `GPTQ_KIWOOM_IS_MOCK` | `bool` | `True` | | `:490` |
| `ServerSettings` (`GPTQ_`) | `host` | `GPTQ_HOST` | `str` | `"0.0.0.0"` | | `:562` |
| 〃 | `port` | `GPTQ_PORT` | `int` | `8000` | 1–65535 | `:566` |
| 〃 | `workers` | `GPTQ_WORKERS` | `int` | `4` | 1–32 | `:572` |
| 〃 | `debug` | `GPTQ_DEBUG` | `bool` | `False` | | `:578` |
| 〃 | `reload` | `GPTQ_RELOAD` | `bool` | `False` | | `:582` |
| `LoggingSettings` (`GPTQ_LOG_`) | `level` | `GPTQ_LOG_LEVEL` | `Literal[DEBUG…CRITICAL]` | `"INFO"` | | `:605` |
| 〃 | `format` | `GPTQ_LOG_FORMAT` | `LogFormat` | `json` | | `:609` |
| 〃 | `file` | `GPTQ_LOG_FILE` | `Path \| None` | `logs/gptquant.log` | `""` → `None` (`:626-634`) | `:613` |
| 〃 | `rotation` | `GPTQ_LOG_ROTATION` | `str` | `"10 MB"` | | `:617` |
| 〃 | `retention` | `GPTQ_LOG_RETENTION` | `str` | `"7 days"` | | `:621` |
| `MLSettings` (`GPTQ_`) | `mlflow_tracking_uri` | `GPTQ_MLFLOW_TRACKING_URI` | `str` | `"sqlite:///mlruns.db"` | | `:652` |
| 〃 | `model_registry_path` | `GPTQ_MODEL_REGISTRY_PATH` | `Path` | `./models` | | `:656` |
| 〃 | `experiment_name` | `GPTQ_EXPERIMENT_NAME` | `str` | `"gptquant"` | | `:660` |
| `SecuritySettings` (`GPTQ_`) | `secret_key` | `GPTQ_SECRET_KEY` | `SecretStr` | placeholder 문자열 | | `:681` |
| 〃 | `cors_origins` | `GPTQ_CORS_ORIGINS` | `list[str]` | `["http://localhost:3000"]` | JSON 배열 또는 쉼표 구분(`:694-707`) | `:685` |
| 〃 | `allowed_hosts` | `GPTQ_ALLOWED_HOSTS` | `list[str]` | `["*"]` | | `:689` |

`Settings` 의 중첩 필드: `database`·`redis`·`openai`·`krx_news`·`quant_airflow_db`·`trading`·`broker`·`server`·`logging`·`ml`·`security` (`:766-776`).

부가 프로퍼티: `OpenAISettings.is_configured`(`:213-216`), `KrxNewsSettings.is_dart_configured`(`:279-282`), `QuantAirflowDBSettings.is_configured`(`:340-343`), `BrokerSettings.is_paper_trading`(`:527-542`, `type=paper` 이거나 `kiwoom` + `kiwoom_is_mock`).

## 데이터 흐름
- **입력**: `get_settings()` 호출자 — `infrastructure/external/toss_news_client.py:131`(`krx_news`), `dart_client.py:125`(`krx_news`), `news_poller.py:72`(`krx_news`), `quant_airflow_db_client.py:323-325`(`quant_airflow_db`), `openai_client.py:152-154`(`openai`), `interfaces/api/main.py:38`, `:133`(`env`·`database`·`redis`·`security.cors_origins`, `main.py:39-75`, `:188`), `interfaces/api/dependencies.py:30`, `scripts/eval/build_replay_events.py:271`(`toss_poll_interval_seconds`). `settings.broker` 는 `infrastructure/brokers/factory.py:102`, `:169-177` 에서 읽는다. 직접 생성 — `tests/integration/conftest.py:21`, `tests/unit/shared/test_settings.py`.
- **처리**: `Settings()` → pydantic-settings 소스(초기 인자 → 환경 변수 → `.env` → secrets)로 최상위 필드 결정 → 중첩 필드는 값이 없으면 `default_factory` 로 각 하위 `BaseSettings()` 를 만들고, 하위 클래스는 자기 `env_prefix` 로 `os.environ` 만 읽는다 → 필드·모델 검증기 실행.
- **출력/부작용**: `Settings` 인스턴스(프로세스 내 `lru_cache`). `.env` 는 현재 작업 디렉터리 기준 상대 경로다(`:748`).
- **외부 의존**: `pydantic>=2.5.0`, `pydantic-settings>=2.1.0`(`pyproject.toml:22-23`, 잠금 2.15.0). `.env`, 위 표의 환경 변수.

## 상태·동시성
`get_settings` 의 `lru_cache(maxsize=1)` 가 프로세스 수명 동안 인스턴스를 고정한다(`:823`). 첫 호출 뒤 환경 변수를 바꾸면 `clear_settings_cache()` 전까지 반영되지 않는다. `get_settings_for_env` 는 캐시를 거치지 않는다(`:865-867`). 그 밖의 가변 상태 없음.

## 에러 처리
검증 실패 시 pydantic `ValidationError` 를 던진다 — 시간 형식(`:422-423`), 거래 창 역전(`:428-429`), Alpaca/Kiwoom 자격 누락(`:510-514`, `:520-524`), URL 형식(`:503-504`), 범위 제약(`ge`/`le`). `get_settings()` 가 처음 불릴 때(대개 모듈 임포트 또는 클라이언트 생성 시) 터진다. 재시도 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:88-91`, `:140-143`, `:181-184`, `:245-248`, `:306-309`, `:363-366`, `:448-451`, `:557-560`, `:600-603`, `:647-650`, `:676-679`, `:746-753`, `:766-776` | `env_file=".env"` 은 최상위 `Settings` 에만 있고(`:748`), 하위 `BaseSettings` 들은 `default_factory` 로 생성돼 `os.environ` 만 읽는다. 그래서 `.env` 에 `GPTQ_DATABASE_URL=…` 처럼 하위 접두사 형식(`.env.example:11-110` 전체가 이 형식)으로 적은 값은 설정에 들어가지 않는다. `.env` 에서 읽히는 것은 `GPTQ_ENV`·`GPTQ_APP_NAME` 과 `GPTQ_<섹션>__<필드>` 형식뿐이다(pydantic-settings 동작, 실행 미확인). 데몬은 이를 우회해 `.env` 값을 셸에서 export 하고(`scripts/news_signal_daemon.sh:31`) 폴러가 `os.environ` 을 직접 읽는다(`scripts/news_signal_poller.py:668`). 셸 export 없이 띄운 API 서버의 `get_settings().database.url` 은 기본 localhost DSN 으로 떨어진다(`interfaces/api/main.py:48`). | 하위 클래스를 `BaseModel` 로 바꾸고 최상위 `Settings` 에서 `GPTQ_DATABASE__URL` 형식으로 일원화하거나, 하위 클래스마다 `env_file=".env"` 를 준다. `.env` 의 `GPTQ_DATABASE_URL` 이 `settings.database.url` 로 들어가는지 확인하는 테스트를 추가한다. |
| 2 | Low | `:750`, `:766-776` | 최상위에서 `GPTQ_DATABASE__POOL_SIZE` 같은 중첩 키를 하나라도 주면 `database` 값이 dict 로 채워져 `default_factory` 가 쓰이지 않고, 그 경우 `GPTQ_DATABASE_URL`(하위 접두사 형식)은 무시될 수 있다(pydantic 중첩 검증은 하위 `BaseSettings.__init__` 의 환경 읽기를 거치지 않음, 실행 미확인). 두 표기가 섞이면 값이 조용히 기본값으로 돌아간다. | #1 과 함께 표기를 하나로 정한다. |
| 3 | Low | `.env.example:52-64` vs `:363-408` | `.env.example` 의 `GPTQ_MAX_POSITION_SIZE`·`GPTQ_MIN_RISK_REWARD_RATIO`·`GPTQ_MAX_DAILY_LOSS`·`GPTQ_POSITION_RISK_PERCENT`·`GPTQ_MIN_SIGNAL_CONFIDENCE`·`GPTQ_MIN_SENTIMENT_SCORE` 는 `GPTQ_TRADING_` 접두사가 없어 무시된다(`extra="ignore"`). 같은 블록의 거래 창은 "Eastern Time 09:30–16:00" 이다. 필드 설명의 "dollars"(`:355`, `:357`, `:379`, `:389`)도 미국 시스템 잔재다. `TradingSettings` 를 읽는 런타임 코드는 없다(Grep `settings.trading` — 테스트만). | `.env.example` 을 고치거나 미사용 `TradingSettings` 를 지운다. |
| 4 | Low | `:637-663` / `interfaces/mcp/tools.py:1576` | MCP `list_models` 가 `ctx.settings.ml.model_dir` 를 읽지만 `MLSettings` 에는 `model_dir` 이 없다(`model_registry_path` 뿐). 지금은 컨테이너에 `Settings` 가 등록되지 않아(`application/container.py` 에 `Settings` 없음, `tools.py:453`) `ctx.settings` 가 `None` 이라 `Path("models")` 로 빠지므로 잠복 결함이다. 등록하는 순간 `AttributeError`. | 호출부를 `model_registry_path` 로 고친다. |
| 5 | Low | `:490`, `scripts/news_signal_poller.py:672` | 같은 환경 변수 `GPTQ_KIWOOM_IS_MOCK` 를 두 파서가 다르게 읽는다. 설정 모듈은 pydantic bool(`"0"`·`"no"` → False), 데몬은 `.lower() != "false"`(`"0"`·`"no"` → True, 모의). 데몬 쪽이 안전 방향이지만 MCP/factory 경로(`factory.py:177`)와 결과가 갈릴 수 있다. | 한 곳(설정 또는 공용 헬퍼)에서만 파싱한다. |
| 6 | Low | `:694-707` | `cors_origins` 는 `list[str]` 이라 pydantic-settings 가 환경 변수 값을 먼저 JSON 으로 디코드한다. 쉼표 구분 문자열(`a,b`)은 `mode="before"` 검증기에 닿기 전에 `SettingsError` 로 실패하므로 `:705-706` 분기는 환경 변수 경로에서 도달하지 않는다(실행 미확인). `.env.example:110` 은 JSON 형식이라 현재는 문제없다. | `NoDecode` 주석을 달거나 쉼표 분기를 지운다. |
| 7 | Low | `:793-804` | `validate_api_keys` 가 레거시 `openai` 를 필수 키로 보고하고, 실제 판정기 키 `ANTHROPIC_API_KEY`(`infrastructure/external/anthropic_client.py:325`, 설정 모듈 밖)는 보지 않는다. 호출자도 없다(Grep). | 메서드 삭제 또는 Anthropic 키 반영. |
| 8 | Low | `:681-692`, `:562-564` | `secret_key` 가 placeholder 기본값이고 `env=prod` 에서도 검증하지 않는다. `allowed_hosts=["*"]`, `host="0.0.0.0"`. `secret_key`·`allowed_hosts` 를 읽는 코드는 없다(Grep). | 미사용이면 삭제, 쓸 거면 prod 에서 기본값 거부. |

## 테스트
`tests/unit/shared/test_settings.py` — 거래 창 기본값(`:9`), 창 역전 거부(`:15`), `HH:MM` 파싱(`:19`), 브로커 기본 paper(`:37`), `GPTQ_BROKER_TYPE` 로 kiwoom 선택(`:43`), 접두사 없는 `BROKER_TYPE` 무시(`:51`), factory 연동(`:58`). `tests/integration/conftest.py:21` 이 테스트용 `Settings` 를 만든다. 비어 있는 시나리오: `.env` 파일에서 하위 설정 읽기(#1), 중첩 `__` 표기, `krx_news`·`quant_airflow_db` 환경 변수 매핑, `get_settings` 캐시 초기화.

## 관련
- [`__init__.py`](__init__.py.md)
- [`shared/logging/logger.py`](../logging/logger.py.md) (`LoggingSettings` 미연결)
- `.env.example`, `scripts/news_signal_daemon.sh:29-50`, `scripts/news_signal_poller.py:664-672`
- `src/daytrade_it/infrastructure/brokers/factory.py`, `src/daytrade_it/interfaces/api/main.py`
