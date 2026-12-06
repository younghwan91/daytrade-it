# `src/daytrade_it/shared/config/__init__.py`

> 기준 커밋 `a5f240c` · 57줄 · 계층: shared · 실매매 경로: 간접

## 역할
`settings.py` 의 설정 클래스·열거형·팩토리 함수를 다시 내보내는 패키지 진입점이다(`__init__.py:14-57`). 로직은 없다. 모듈 docstring 은 아직 "GPT Quant v2" 라고 적혀 있다(`:2`). 데몬 경로의 Toss·DART·quant-airflow 클라이언트가 이 경로로 `get_settings` 를 임포트한다(`infrastructure/external/toss_news_client.py:41`, `dart_client.py:29`, `news_poller.py:28`, `quant_airflow_db_client.py:323`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Settings`, `get_settings`, `get_settings_for_env`, `clear_settings_cache` | class/function | [`settings.py`](settings.py.md) 참고 | |
| `DatabaseSettings`, `RedisSettings`, `OpenAISettings`, `KrxNewsSettings`, `QuantAirflowDBSettings`, `TradingSettings`, `BrokerSettings`, `ServerSettings`, `LoggingSettings`, `MLSettings`, `SecuritySettings` | class | | 중첩 설정 모델 |
| `Environment`, `LogFormat`, `BrokerType` | StrEnum | | |

## 데이터 흐름
- **입력**: 패키지 경로 임포트 — `infrastructure/external/dart_client.py:29`, `toss_news_client.py:41`, `news_poller.py:28`, `openai_client.py:31`, `:152`, `quant_airflow_db_client.py:323`, `interfaces/mcp/tools.py:429`, `scripts/eval/build_replay_events.py:50`.
- **처리**: 임포트만.
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic-settings`(설정 모듈 경유).

## 상태·동시성
없음. 캐시 상태는 `settings.get_settings` 의 `lru_cache` 에 있다.

## 에러 처리
해당 없음.

## 심층 리뷰
발견 없음(재수출뿐). 설정 결함은 [`settings.py`](settings.py.md) 에 적었다.

## 테스트
직접 테스트 없음. `tests/unit/shared/test_settings.py` 는 `settings` 모듈을 직접 임포트한다(`:5`).

## 관련
- [`settings.py`](settings.py.md)
