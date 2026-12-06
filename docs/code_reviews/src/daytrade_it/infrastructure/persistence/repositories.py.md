# `src/daytrade_it/infrastructure/persistence/repositories.py`

> 기준 커밋 `a5f240c` · 703줄 · 계층: infrastructure · 실매매 경로: 간접(`SignalRepository.add`)

## 역할
도메인 엔티티별 리포지토리 5종을 구현한다(`repositories.py:25-703`). News/Signal/Trade/Position 은 `BaseRepository` 를 상속하고, `PriceBarRepository` 는 dict 기반 독립 클래스다(`:540-703`). 크론 데몬이 실제로 쓰는 것은 `UnitOfWork.signals.add`(상속 메서드) 하나다(`scripts/news_signal_poller.py:496`). 나머지 조회 메서드는 MCP 도구(`interfaces/mcp/tools.py:423-439` DI)와 핸들러(`application/handlers/{trade_execution,signal_generation,news_analysis}.py`, TYPE_CHECKING)를 위한 gpt-quant-v2 유래 계약이다. `AutoTrader` 는 `execute_trade` 에 DB 리포지토리가 아니라 메모리 조회 객체(`_SignalLookup`, `auto_trader.py:396-402,420,564`)를 넘긴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `NewsRepository` | class | `find_by_ticker`, `find_by_date_range`, `find_by_source`, `find_unanalyzed` | JSONB `contains` 로 종목 검색(`:25-134`) |
| `SignalRepository` | class | `find_active(page, page_size)`, `find_by_ticker(ticker, include_expired, …)`, `find_high_confidence(min_confidence, …)`, `find_by_news_article(id)` | 만료는 `datetime.now(UTC)` 기준(`:137-251`) |
| `TradeRepository` | class | `find_by_date_range`, `find_open_trades`, `find_by_ticker`, `find_by_signal`, `calculate_pnl` | `:254-412` |
| `PositionRepository` | class | `find_by_ticker`, `find_open_positions`, `find_long_positions`, `find_short_positions`, `get_total_exposure` | `:415-537` |
| `PriceBarRepository` | class | `get_bars`, `get_latest_bar`, `add_bar(s)`, `get_bars_count`, `delete_bars` | dict 입출력(`:540-703`) |

## 데이터 흐름
- **입력**: `AsyncSession`(UoW 주입, `unit_of_work.py:56-89`), `Ticker` 또는 문자열(`.upper()` 처리), UTC/aware datetime.
- **처리**: SQLAlchemy `select` 구성 → `BaseRepository._execute_query`(`base_repository.py:235-257`) → `model.to_entity()`.
- **출력/부작용**: 엔티티 리스트·dict. `add_bar(s)`/`delete_bars` 는 flush 까지 한다(`:622-623,636-637,701-702`).
- **외부 의존**: SQLAlchemy, PostgreSQL JSONB(`NewsArticleModel.tickers.contains`, `:57`).

## 상태·동시성
세션 참조만 가진다. 없음.

## 에러 처리
잡는 예외가 없다. `PositionRepository.find_by_ticker` 는 `scalar_one_or_none`(`:440`)이라 같은 종목 행이 둘이면 `MultipleResultsFound` 인데, `uq_positions_ticker` 제약(`models.py:291`)이 이를 막는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `repositories.py:150-172` vs `interfaces/mcp/tools.py:603,731-734` | `SignalRepository.find_active` 는 `page`, `page_size` 만 받는데 MCP 도구는 `find_active(ticker=...)`, `find_active(ticker=..., min_confidence=...)` 로 부른다. 실제 DB 리포지토리를 주입하면(`tools.py:438-439`) `TypeError` 가 난다. 두 호출 모두 `except Exception: pass` 로 삼켜져(`tools.py:618-619`, `:764-765`) 오류 없이 빈 신호 목록이 반환된다. 테스트는 가짜 리포지토리(`tests/unit/interfaces/mcp/test_tools.py:47`)라 이를 잡지 못한다. 실매매 경로(`execute_trade` → `get_by_id`, `tools.py:930`)는 영향이 없다. | `find_active(ticker=None, min_confidence=None, …)` 를 구현하거나 호출부를 `find_by_ticker`/`find_high_confidence` 로 바꾸고, 실제 클래스 시그니처로 계약 테스트를 추가한다. |
| 2 | Low | `repositories.py:517` | `get_total_exposure` 가 `page_size=1000` 첫 페이지만 합산한다. | 집계 쿼리로 바꾸거나 페이지를 끝까지 돈다. |
| 3 | Low | `repositories.py:287-292` | `TradeRepository.find_by_date_range` 가 `created_at` 으로 거른다. docstring "trades within a date range"(`:275`)만으로는 체결·청산 시각 기준인지 알 수 없다. `calculate_pnl` 은 `closed_at` 을 쓴다(`:395-398`). | 기준 컬럼을 docstring 에 명시하거나 인자로 받는다. |
| 4 | Low | `repositories.py:485-504` | `find_short_positions` 는 KRX 개인 롱 전용 운용(`interfaces/mcp/tools.py:1117-1120`)에서 의미가 없는 레거시다. | 정리 대상으로 표시한다. |

## 테스트
직접 테스트 없음(Grep `SignalRepository|TradeRepository|PositionRepository|NewsRepository|PriceBarRepository` in tests: MCP 테스트의 가짜 클래스만 있다, `tests/unit/interfaces/mcp/test_tools.py:47`).
비어 있는 시나리오: 실제 클래스 시그니처와 MCP 호출부의 일치, 만료 필터, JSONB `contains`, `calculate_pnl` 집계.

## 관련
- `src/daytrade_it/infrastructure/persistence/base_repository.py`, `models.py`, `unit_of_work.py`
- `src/daytrade_it/interfaces/mcp/tools.py`, `src/daytrade_it/application/trading/auto_trader.py`(`_SignalLookup`)
