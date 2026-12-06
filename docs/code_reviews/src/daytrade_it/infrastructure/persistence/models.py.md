# `src/daytrade_it/infrastructure/persistence/models.py`

> 기준 커밋 `a5f240c` · 382줄 · 계층: infrastructure · 실매매 경로: 간접(`trading_signals` 저장·중복 확인)

## 역할
gptquant DB 의 SQLAlchemy ORM 모델 5개와 도메인 엔티티 ↔ 모델 변환(`to_entity`/`from_entity`)을 정의한다(`models.py:1-382`). 스키마 정본은 alembic 초기 마이그레이션이며(`alembic/env.py:20` 이 `Base` 를 임포트), 컬럼 정의는 마이그레이션(`alembic/versions/20260913_1943_917480f365fd_…py:23-110`)과 일치한다. 데몬이 실제로 쓰는 테이블은 `trading_signals` 다(`scripts/news_signal_poller.py:99,358-363,496`). `trades`/`positions`/`price_bars`/`news_articles` 는 MCP 도구·핸들러의 리포지토리 계약용이다(gpt-quant-v2 유래 구조).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Base` | DeclarativeBase | — | `:33-36` |
| `NewsArticleModel` | ORM | `news_articles`; `tickers` JSONB+GIN, 감성 3필드, `analysis_result` JSON | `:39-127` |
| `TradingSignalModel` | ORM | `trading_signals`; `ticker`, `direction`, `confidence Numeric(4,3)`, `source`, 예측치, `expires_at`, `metadata_json` JSON, `news_article_id` | `:130-197` |
| `TradeModel` | ORM | `trades`; 수량·진입/청산가·상태·pnl·fees·시각 | `:200-269` |
| `PositionModel` | ORM | `positions`; `ticker` UNIQUE | `:272-323` |
| `PriceBarModel` | ORM | `price_bars`; OHLCV+vwap+timeframe, (ticker,timestamp,timeframe) UNIQUE | `:326-382`, `to_dict`/`from_dict` |

## 데이터 흐름
- **입력**: 도메인 엔티티(`domain/entities/{news,signal,trade,position}.py`)와 DB 행.
- **처리**: `from_entity` 는 값 객체(`Ticker`, `Confidence`, `Sentiment`)를 원시값으로 풀고(`:109-127,180-197,251-269,310-323`), `to_entity` 는 다시 감싼다(`:78-106,160-177,230-248,294-307`). Numeric 은 Decimal 로 읽혀 `float(...)` 로 변환된다(`:87-89,169`).
- **출력/부작용**: ORM 객체. 시각 컬럼은 모두 `DateTime(timezone=True)`(`:45-46,54,136-137,149,…`). 데몬이 저장하는 `metadata_json` 값은 호출자가 문자열로 만든다(`application/signals/entry_filter.py:168-175`).
- **외부 의존**: SQLAlchemy, PostgreSQL 방언(`JSONB`, `UUID`, `:18-19`).

## 상태·동시성
없음(선언적 모델).

## 에러 처리
없음. 값 객체 검증 실패(`Ticker`, `SignalDirection(...)` 등)는 `to_entity` 에서 그대로 전파된다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `models.py:151,153-158` | 데몬이 판정 쌍마다 `news_article_id = ? AND ticker = ?` 로 중복을 확인하는데(`scripts/news_signal_poller.py:358-363`) `news_article_id` 인덱스도, (news_article_id, ticker) 유니크 제약도 없다. `ix_trading_signals_ticker`(`:154`) 덕분에 순차 스캔은 피하지만 종목별 누적 행을 모두 거르고, 중복 방지는 프로세스 잠금(`news_signal_poller.py` lock)과 check-then-insert 에만 기댄다. | `(news_article_id, ticker)` 인덱스(가능하면 UNIQUE)를 새 alembic 리비전으로 추가한다. |
| 2 | Low | `models.py:47,138,208,280` | `version` 컬럼이 SQLAlchemy `version_id_col` 로 연결되지 않아 낙관적 잠금이 없다. `BaseRepository.update` 는 merge 로 덮어쓴다(`base_repository.py:186-189`). | 필요하면 `__mapper_args__ = {"version_id_col": version}`. |
| 3 | Low | `models.py:65,67,142` | `Numeric` 컬럼을 `Mapped[float]` 로 선언했지만 실제로는 `Decimal` 이 온다(`to_entity` 가 `float()` 로 보정). | `Mapped[Decimal]` 로 고친다. |
| 4 | Low | `models.py:339` | `price_bars.volume` 이 32비트 `Integer` 다. 일 거래량이 21억 주를 넘는 종목이 있으면 넘친다(실제 사례 여부 미확인). 이 테이블에 쓰는 런타임 경로는 찾지 못했다. | `BigInteger`. |

## 테스트
직접 테스트 없음(Grep `TradingSignalModel|NewsArticleModel` in tests: 없음). 데몬 테스트는 `UnitOfWork` 를 대체해 모델을 거치지 않는다(`tests/unit/scripts/test_news_signal_poller.py:176,302`).
비어 있는 시나리오: 엔티티 ↔ 모델 왕복 변환, Numeric 정밀도(4,3) 경계(confidence 1.0 등).

## 관련
- `src/daytrade_it/infrastructure/persistence/repositories.py`, `base_repository.py`
- `alembic/versions/20260913_1943_917480f365fd_initial_schema_news_articles_trading_.py`
- `src/daytrade_it/domain/entities/`
