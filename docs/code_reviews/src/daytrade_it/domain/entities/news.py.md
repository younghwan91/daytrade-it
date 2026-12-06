# `src/daytrade_it/domain/entities/news.py`

> 기준 커밋 `a5f240c` · 88줄 · 계층: domain · 실매매 경로: 예

## 역할
뉴스 기사·DART 공시를 표현하는 도메인 엔티티다(`news.py:12-88`). 토스 뉴스(`infrastructure/external/toss_news_client.py:93`),
DART(`infrastructure/external/dart_client.py:90`), 리플레이(`application/replay/events.py:48`)가 이 타입으로 기사를 만들고,
라이브 데몬(`scripts/news_signal_poller.py:83,288,540`)과 진입 후보 생성(`application/signals/news_entry.py:56,76`)이 소비한다.
`category`·`disclosure_type` 은 KRX 이전 때 추가된 필드다(`:25-31`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `NewsArticle` | Entity | `title(1..1000), content(>=1), summary, source(1..200), url: HttpUrl, published_at, tickers: list[Ticker], sentiment, analysis_result, category(<=50), disclosure_type(<=200)` | `:34-44` |
| `is_analyzed` / `has_tickers` / `ticker_count` | property | `-> bool/int` | `:55-68` |
| `mentions_ticker` | 메서드 | `(Ticker) -> bool` | `:70-72` |
| `add_ticker` / `set_sentiment` / `set_analysis_result` | 메서드 | 상태 변경 + `touch()` | `:74-88` |

## 데이터 흐름
- **입력**: 위 클라이언트들이 외부 기사 → `NewsArticle` 로 변환. `published_at` 의 시간대는 공급원 그대로다(이 클래스는 검사하지 않는다).
- **처리**: pydantic 필드 검증. `news_entry.py:76-77` 은 `model_copy(update={"tickers": [ticker]})` 로 종목 하나짜리 사본을 만들어 `SignalGenerator.generate_from_news` 에 넘긴다.
- **출력/부작용**: 없음. ORM 변환은 `infrastructure/persistence/models.py:86-92`.
- **외부 의존**: `pydantic.HttpUrl`, `value_objects.Sentiment`·`Ticker`.

## 상태·동시성
가변 엔티티. `add_ticker` 는 리스트를 제자리 변경한다(`:76-77`) — `validate_assignment` 가 돌지 않으므로 검증 없이 들어간다(`Ticker` 타입이면 문제 없음).

## 에러 처리
필드 제약 위반 시 `ValidationError`. 메서드는 예외를 던지지 않는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:39` | `published_at` 에 시간대 요구가 없다. naive 와 aware 가 섞이면 비교(신선도 필터 등)에서 `TypeError` 가 난다. 레포는 KST aware 를 쓰는 것으로 보이나 엔티티가 강제하지 않는다(미확인: 모든 생성 경로의 tz). | `AwareDatetime` 타입으로 바꾼다. |
| 2 | Low | `application/handlers/news_analysis.py:18` | 그 핸들러가 이 모듈에서 `SentimentAnalysis` 를 import 하지만 이 파일에는 그런 이름이 없다. 핸들러가 import 단계에서 깨진다(`handlers/__init__.py:20-37` 주석이 인정). 이 파일의 결함이 아니라 참조 쪽 결함이다. | 핸들러를 고치거나 제거한다(이 파일은 그대로). |

## 테스트
`tests/unit/domain/test_entities.py:80-94`(`test_create_news_article`, 1건). `add_ticker` 중복 방지, `mentions_ticker`, 필드 길이 경계 미검증.
실사용 경로는 `tests/unit/application/signals/test_news_entry.py`, `tests/unit/infrastructure/test_news_poller.py` 가 간접 검증한다.

## 관련
- [base.py](base.py.md), [signal.py](signal.py.md), [../value_objects/ticker.py](../value_objects/ticker.py.md), [../value_objects/sentiment.py](../value_objects/sentiment.py.md)
- [../../../../../../src/daytrade_it/application/signals/news_entry.py](../../../../../../src/daytrade_it/application/signals/news_entry.py)
