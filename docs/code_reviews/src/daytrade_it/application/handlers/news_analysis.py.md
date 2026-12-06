# `src/daytrade_it/application/handlers/news_analysis.py`

> 기준 커밋 `a5f240c` · 269줄 · 계층: application · 실매매 경로: 아니오 (import 불가)

## 역할
gpt-quant-v2(미국 시스템)의 뉴스 분석 핸들러다. Tiingo 에서 뉴스를 받고 OpenAI 로 감성을 매겨 저장하고 Redis 로 이벤트를 낸다(`news_analysis.py:1-6`, `67-77`). 현재 모듈 최상위 import 두 개가 존재하지 않는 이름을 가리켜(`news_analysis.py:18` `SentimentAnalysis`, `:19` `NewsAnalyzedEvent`) import 자체가 실패하고, `handlers/__init__.py:91-95` 가 이를 삼킨다. 호출자도 없다. daytrade-it 의 실제 뉴스 판정은 `infrastructure/external/anthropic_client.py`(claude-haiku-5-5)와 `application/news`·데몬 경로가 한다(CLAUDE.md "뉴스 LLM 판정"). 죽은 레거시 코드다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `AnalyzeNewsCommand` | dataclass | `ticker: str, hours_back=24, correlation_id=None` | (`news_analysis.py:45-51`) |
| `NewsAnalysisResult` | dataclass | `ticker, articles_fetched, articles_analyzed, average_sentiment, sentiment_direction, confidence, top_articles` | (`news_analysis.py:54-64`) |
| `NewsAnalysisHandler` | 클래스 | `__init__(tiingo_client, openai_client, news_repository, pubsub)` | (`news_analysis.py:67-90`) |
| `NewsAnalysisHandler.handle` | async 메서드 | `(command) -> NewsAnalysisResult` | (`news_analysis.py:92-209`) |
| `register_news_handlers` | 함수 | `(bus, handler) -> None` | 버스에 `handler.handle` 등록 (`news_analysis.py:267-269`) |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `NewsAnalysisHandler`·`AnalyzeNewsCommand` 결과 이 파일과 `handlers/__init__.py` 뿐). 의도된 입력은 종목 문자열과 조회 시간(시간 단위).
- **처리**: `Ticker` 생성(`news_analysis.py:109`) → `tiingo.get_news(start_date=now(UTC)−hours_back)`(`:112-116`) → `NewsArticle` 변환, 날짜 파싱(`:131-142`, `_parse_date` `:243-263`) → 세마포어 5 로 `openai.analyze_sentiment` 병렬 호출(`:211-241`) → 평균 점수 ±0.2 로 방향 결정(`:149-163`) → 기사별 `news_repo.save`(`:166-167`) → `pubsub.publish("news.analyzed", …)`(`:170-176`) → 상위 5건 요약 반환(`:186-209`).
- **출력/부작용**: DB 저장(`NewsRepository`), Redis 채널 `news.analyzed` 발행, OpenAI·Tiingo 네트워크 호출.
- **외부 의존**: `TiingoClient`, `OpenAIClient`, `NewsRepository`, `RedisPubSub`(TYPE_CHECKING, `news_analysis.py:22-40`). `infrastructure/messaging/redis_pubsub` 모듈과 `application/cqrs` 패키지는 저장소에 없다.

## 상태·동시성
핸들러는 의존성만 보관한다. 기사 분석은 `asyncio.Semaphore(5)` + `gather` 로 병렬이며(`news_analysis.py:217-240`), 각 작업이 같은 `NewsArticle` 객체의 `sentiment` 를 바꾼다(객체별 1회라 경합 없음).

## 에러 처리
기사별 OpenAI 예외는 모두 잡아 WARNING 만 남기고 감성 없이 넘어간다(`news_analysis.py:232-237`). Tiingo·저장·발행 예외는 전파한다. 날짜 파싱 실패는 현재 시각으로 대체한다(`news_analysis.py:245-246`, `263`). 재시도·타임아웃 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `news_analysis.py:18-19` | `SentimentAnalysis` 는 `domain/entities/news.py` 에 없고(정의는 `NewsArticle` `news.py:12` 뿐), `NewsAnalyzedEvent` 는 `domain/events/trading_events.py` 에 없다(실제 `NewsAnalyzed` `:17`). 모듈이 import 되지 않는다. `handlers/__init__.py:91-95` 가 이를 숨겨 공개 이름으로 노출되는 것처럼 보인다. | 호출자가 없으므로 파일을 지운다. 남긴다면 import 를 고치고 import 스모크 테스트를 단다. |
| 2 | Low | `news_analysis.py:222-231` | 감성 판정을 OpenAI 로 한다. 레포 규칙은 뉴스 LLM 판정에 `claude-haiku-5-5`·프롬프트 캐싱·Batch API 를 요구한다(CLAUDE.md). 되살리면 규칙 위반이다. | 되살리지 않는다. 필요하면 `anthropic_client.py` 경로를 쓴다. |
| 3 | Low | `news_analysis.py:245-246`, `263` | 날짜가 없거나 파싱되지 않으면 기사 시각을 `now()` 로 찍는다. 과거 기사가 최신 기사로 저장되어 시점 정보가 왜곡된다. | 파싱 실패 기사는 버리거나 `published_at=None` 으로 표시한다. |
| 4 | Low | `news_analysis.py:145`, `195` | 판정 실패 기사도 `analyzed_articles` 에 남아 `articles_analyzed` 와 이벤트 `article_count`(`:172`)에 포함된다. | 감성이 붙은 기사 수를 따로 센다. |
| 5 | Low | `news_analysis.py:267-269` | `bus.register(AnalyzeNewsCommand, handler.handle)` 은 bound method 를 핸들러로 넘긴다. `application/bus.py:102` 는 `handler.handle(cmd)` 를 부르므로 연결하면 `AttributeError` 다. TYPE_CHECKING 경로 `application.cqrs.bus`(`:36`)도 존재하지 않는다. | 1번과 함께 정리한다. |
| 6 | Low | `news_analysis.py:176` | 발행 채널 `news.analyzed` 는 `interfaces/websocket/events.py:23-27` 의 구독 패턴(`gptquant.events.*`)과 맞지 않는다. | 1번과 함께 정리한다. |

## 테스트
이 모듈을 import 하는 테스트가 없다(`handlers/__init__.py:26-28` NOTE 도 같은 내용). import 스모크조차 없어 깨진 상태가 드러나지 않는다.

## 관련
- [`__init__.py`](__init__.py.md)
- `src/daytrade_it/domain/entities/news.py`, `src/daytrade_it/domain/events/trading_events.py`
- `src/daytrade_it/infrastructure/external/anthropic_client.py` (현행 뉴스 판정)
