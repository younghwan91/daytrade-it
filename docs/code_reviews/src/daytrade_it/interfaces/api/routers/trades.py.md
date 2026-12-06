# `src/daytrade_it/interfaces/api/routers/trades.py`

> 기준 커밋 `a5f240c` · 257줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`/api/v1/trades` REST 라우터(`src/daytrade_it/interfaces/api/main.py:367`)다. gpt-quant-v2 레거시 자리표시자로, 목록은 빈 페이지(`trades.py:156-162`), 요약은 0/None 고정값(`trades.py:198-214`), 단건은 항상 404(`trades.py:229-230`), 신호 기반 주문 실행(`POST ""`)은 신호 조회 없이 항상 404(`trades.py:252-257`)다. 브로커 주문을 내지 않는다 — 실제 주문 경로는 `AutoTrader` → `interfaces/mcp/tools.py::execute_trade` 다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | (`trades.py:21`) | prefix `/api/v1/trades` |
| `TradeResponse` | pydantic class | `id, signal_id, ticker, direction, quantity, entry/exit_price, status: TradeStatus, pnl, fees, filled_at, closed_at, notional_value, return_pct, created_at, updated_at` (`trades.py:29-50`) | |
| `TradeCreateRequest` | pydantic class | `signal_id: UUID, quantity>0, limit_price>0?` — 설명상 limit 없으면 시장가 (`trades.py:53-62`) | |
| `TradeManualCreateRequest` | pydantic class | `ticker(6자), direction, quantity>0, limit_price?` (`trades.py:65-77`) | 사용처 없음 |
| `TradeSummary` | pydantic class | 거래 수·승패 수·총/순손익·수수료·승률·평균 손익·손익비·기간 (`trades.py:80-111`) | |
| `list_trades` | GET `""` | `(ticker?, status?, date_from?, date_to?, page, page_size) -> PaginatedResponse[TradeResponse]` (`trades.py:119-162`) | 빈 페이지 |
| `get_trade_summary` | GET `/summary` | `(date_from?, date_to?, ticker?) -> TradeSummary` (`trades.py:165-214`) | 0 고정 |
| `get_trade` | GET `/{trade_id}` | `(trade_id: UUID) -> TradeResponse` (`trades.py:217-230`) | 항상 404 |
| `create_trade` | POST `""` (201) | `(TradeCreateRequest) -> TradeResponse` (`trades.py:233-257`) | 항상 404 |

## 데이터 흐름
- **입력**: HTTP. 등록 `main.py:367`. 테스트 `tests/integration/test_api_trades.py`.
- **처리**: 없음(입력 검증 외 로직 없음).
- **출력/부작용**: 없음.
- **외부 의존**: `fastapi`, `pydantic`, `domain.entities.{signal,trade}`.

## 상태·동시성
없음.

## 에러 처리
FastAPI 기본 422 와 고정 404 뿐.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `trades.py:53-62` | 주문 요청이 호출자 `quantity` 를 받고 "limit 없으면 시장가"를 문서화한다. 이 시스템의 주문 계약(수량 1주 고정·시장가 거부, `src/daytrade_it/interfaces/mcp/tools.py:851`, `:917-924`)과 정면으로 다르다. 현재는 항상 404 라 무해하지만 배선하면 안전장치를 우회하는 경로가 된다 | 배선 시 `execute_trade` 를 그대로 호출하게 하고 `quantity` 필드를 없앤다 |
| 2 | Low | `trades.py:198-214` | 실데이터 없이 0 값 요약을 200 으로 돌려준다. 승률 필드만 있고 손익비·기대값 중심 보고(CLAUDE.md 연구 절차)와도 맞지 않는 레거시 스키마다 | 501 또는 stub 표기 |
| 3 | Low | `trades.py:65-77` | `TradeManualCreateRequest` 는 어느 엔드포인트도 쓰지 않는다(Grep 0건) | 제거 |
| 4 | Low | `trades.py:49-50` | pydantic v2 에서 deprecated 인 `class Config` | `model_config = ConfigDict(from_attributes=True)` |

## 테스트
`tests/integration/test_api_trades.py`(14건). 비어 있는 시나리오: 실제 동작이 없으므로 검증할 계산·주문이 없다.

## 관련
- [`../main.py`](../main.py.md), [`../schemas.py`](../schemas.py.md)
- [`../../mcp/tools.py`](../../mcp/tools.py.md) — 실제 주문 관문 `execute_trade`
