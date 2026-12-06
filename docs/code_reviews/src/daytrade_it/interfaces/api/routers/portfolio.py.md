# `src/daytrade_it/interfaces/api/routers/portfolio.py`

> 기준 커밋 `a5f240c` · 329줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`/api/v1/portfolio` REST 라우터(`src/daytrade_it/interfaces/api/main.py:368`)다. gpt-quant-v2 레거시 자리표시자로, 개요·성과는 0/None 고정값(`portfolio.py:187-202`, `275-295`), 포지션 목록은 빈 페이지(`portfolio.py:234-240`), 청산은 티커 검증 후 항상 404(`portfolio.py:325-329`)다. 브로커·장부(`data/auto_trader*/`)와 연결되지 않는다. 스키마에 공매도·마진 필드가 있어 KRX 현물 1주 매매 시스템과 맞지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | (`portfolio.py:20`) | prefix `/api/v1/portfolio` |
| `PositionResponse` | pydantic class | `id, ticker, quantity, average_price, current_price, market_value, cost_basis, unrealized_pnl, return_pct, is_long, opened_at, …` (`portfolio.py:28-46`) | |
| `PortfolioOverview` | pydantic class | `total_value, cash_balance, …, short_positions, margin_used, day_pnl, day_pnl_pct, updated_at` (`portfolio.py:49-64`) | |
| `PerformanceMetrics` | pydantic class | 수익률·샤프·소르티노·MDD·변동성·베타·알파·승률·손익비·칼마 (`portfolio.py:67-131`) | |
| `ClosePositionRequest` | pydantic class | `quantity>0?, limit_price>0?` — 설명상 limit 없으면 시장가 (`portfolio.py:134-146`) | |
| `ClosePositionResponse` | pydantic class | (`portfolio.py:149-158`) | |
| `get_portfolio_overview` | GET `""` | `-> PortfolioOverview` (`portfolio.py:166-202`) | 모두 0 |
| `list_positions` | GET `/positions` | `(ticker?, side?∈{long,short}, page, page_size) -> PaginatedResponse[PositionResponse]` (`portfolio.py:205-240`) | 빈 페이지 |
| `get_performance_metrics` | GET `/performance` | `(date_from?, date_to?, benchmark?) -> PerformanceMetrics` (`portfolio.py:243-295`) | 수익 0, 나머지 None |
| `close_position` | POST `/positions/{ticker}/close` | `(ticker, ClosePositionRequest) -> ClosePositionResponse` (`portfolio.py:298-329`) | 티커 검증(400) 후 항상 404 |

## 데이터 흐름
- **입력**: HTTP. 등록 `main.py:368`. 테스트 `tests/integration/test_api_portfolio.py`.
- **처리**: `close_position` 만 `Ticker(value=ticker)` 검증(`portfolio.py:317-323`).
- **출력/부작용**: 없음. `datetime.now(UTC)` 타임스탬프만.
- **외부 의존**: `fastapi`, `pydantic`, `domain.value_objects.ticker`.

## 상태·동시성
없음.

## 에러 처리
티커 형식 오류 → 400, 그 외 FastAPI 기본 422.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `portfolio.py:187-202`, `275-295` | 실데이터 없이 0 값을 200 으로 돌려준다. 호출자는 "잔고 0·수익 0"과 "미구현"을 구분할 수 없다 | 501 또는 stub 표기 |
| 2 | Low | `portfolio.py:142-146` | 청산 요청 스키마가 "limit 없으면 시장가"를 문서화한다. 이 시스템은 시장가 주문을 거부한다(`src/daytrade_it/interfaces/mcp/tools.py:917-924`, `:1073`). 배선 시 계약 충돌 | `limit_price` 를 필수로 바꾼다 |
| 3 | Low | `portfolio.py:58-61`, `220-224` | `short_positions`·`margin_used`·`side=short` 필터는 KRX 개인 현물 계좌(공매도 불가, `tools.py:971-974`)에 해당하지 않는 레거시 필드다 | 제거 |
| 4 | Low | `portfolio.py:185` | 함수 안 `from datetime import UTC` 지역 임포트(모듈 상단에 `datetime` 이미 임포트) | 상단으로 옮긴다 |

## 테스트
`tests/integration/test_api_portfolio.py`(17건: 빈 개요, 청산 404·400·422 경로 등, `:16`, `:195-256`). 비어 있는 시나리오: 실데이터가 없으므로 검증할 계산이 없다.

## 관련
- [`../main.py`](../main.py.md), [`../schemas.py`](../schemas.py.md)
- [`../../mcp/tools.py`](../../mcp/tools.py.md) — 실제 `close_position`·`get_portfolio`
