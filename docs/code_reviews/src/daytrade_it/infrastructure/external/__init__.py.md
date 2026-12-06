# `src/daytrade_it/infrastructure/external/__init__.py`

> 기준 커밋 `a5f240c` · 115줄 · 계층: infrastructure · 실매매 경로: 간접

## 역할
외부 API 클라이언트 패키지의 재수출 모음이다(`__init__.py:1-115`). 레거시(Polygon, OpenAI, Tiingo, 영어 프롬프트)와 현행(quant-airflow DB, Toss, DART, NewsPoller) 심볼을 한곳에 모은다. 실매매 경로에 있는 이유는 내용이 아니라 부작용 때문이다: 하위 모듈 하나(`...external.anthropic_client` 등)를 임포트해도 파이썬은 이 `__init__` 을 먼저 실행하므로 9개 모듈이 모두 즉시 임포트된다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DartClient`, `map_dart_disclosure_to_domain` | 재수출 | | `dart_client`(`:3-6`) |
| `CircuitState`, `NewsPoller` | 재수출 | | `news_poller`(`:7-10`) |
| `OpenAIClient` 외 4개 | 재수출 | | `openai_client`(`:11-17`) |
| `PolygonClient`, DTO·캐시 8개, `PolygonRateLimiter` | 재수출 | | `polygon_client`(`:18-36`, `RateLimiter` 별칭) |
| `SENTIMENT_*`, `format_sentiment_user_prompt` | 재수출 | | `prompts`(`:37-42`) |
| `QuantAirflowDBClient` 외 DTO 6개 | 재수출 | | `quant_airflow_db_client`(`:43-51`) |
| `NewsItem`, `TiingoClient`, `TiingoRateLimiter` | 재수출 | | `tiingo_client`(`:52-58`) |
| `TossNewsClient`, `map_toss_article_to_domain` | 재수출 | | `toss_news_client`(`:59-62`) |

## 데이터 흐름
- **입력**: 패키지 수준 `from daytrade_it.infrastructure.external import X` 를 쓰는 곳은 테스트 3곳뿐이고 모두 하위 모듈을 꺼낸다(`tests/unit/infrastructure/test_anthropic_client.py:176`, `test_toss_news_client.py:246`, `test_quant_airflow_db_client.py:318`). 그러나 하위 모듈을 임포트하는 모든 코드(데몬 `scripts/news_signal_poller.py:88-97`, `src/daytrade_it/application/signals/entry_filter.py:45`, `news_entry.py:20-21` 등)가 이 파일을 거친다.
- **처리**: 모듈 임포트 9개(`:3-62`).
- **출력/부작용**: 임포트 시 `openai_client`(tenacity), `polygon_client`, `tiingo_client`, `dart_client`·`toss_news_client`·`news_poller`(krx_news_client), `quant_airflow_db_client`(psycopg2, krx_quant_core) 가 모두 로드되고 각 모듈 로거가 생성된다.
- **외부 의존**: 위 하위 모듈들의 의존 전부.

## 상태·동시성
없음.

## 에러 처리
없음. 하위 모듈 하나라도 임포트에 실패하면 패키지 전체 임포트가 실패한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:11-36`, `:52-58` | 실매매 데몬이 `anthropic_client`·`toss_news_client`·`quant_airflow_db_client` 만 필요해도 레거시 `openai_client`·`polygon_client`·`tiingo_client` 가 함께 임포트된다. 레거시 모듈의 의존(예: `tenacity`) 이 빠지거나 임포트 오류가 생기면 데몬이 기동하지 못한다. 쓰지 않는 코드가 실매매 기동 경로에 걸려 있는 결합이다. | `__init__.py` 를 비우거나(docstring 만) 레거시 재수출을 제거한다. 패키지 수준 임포트를 쓰는 코드가 테스트 3곳뿐이고 모두 하위 모듈을 직접 꺼내므로 영향이 작다. |
| 2 | Low | `:64-115` | 현행 핵심 심볼이 빠져 있다: `AnthropicClient`·`ArticleFeatures`(anthropic_client), `StockInfo`·`RegularSessionClose`·`judged_at_to_kst`(quant_airflow_db_client), `fetch_article_detail`·`extract_full_body`(toss_news_client), `dart_disclosure_db` 전체. 재수출 목록이 레거시 중심이라 패키지 표면이 실제 사용과 맞지 않는다. | 1번 제안대로 재수출을 없애고 하위 모듈 직접 임포트로 통일한다. |

## 테스트
전용 테스트 없음. 하위 모듈 테스트가 임포트할 때마다 간접 실행된다.

## 관련
- 같은 디렉터리의 각 모듈 리뷰: `./anthropic_client.py.md`, `./toss_news_client.py.md`, `./quant_airflow_db_client.py.md`, `./openai_client.py.md`, `./polygon_client.py.md`, `./tiingo_client.py.md`
