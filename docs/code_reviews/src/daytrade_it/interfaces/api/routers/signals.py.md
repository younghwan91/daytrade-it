# `src/daytrade_it/interfaces/api/routers/signals.py`

> 기준 커밋 `a5f240c` · 241줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`/api/v1/signals` REST 라우터(`src/daytrade_it/interfaces/api/main.py:366`)다. gpt-quant-v2 레거시 자리표시자로, 목록은 빈 페이지(`signals.py:139-146`), 단건·삭제는 항상 404(`signals.py:161-162`, `239-241`)다. `create_signal` 만 실제 도메인 엔티티 `TradingSignal` 을 만들지만 저장하지 않고 그대로 201 로 돌려준다(`signals.py:184-220`). 이 레포의 실제 신호(뉴스 판정 → `AutoTrader`)와 무관하다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | (`signals.py:21`) | prefix `/api/v1/signals` |
| `SignalResponse` | pydantic class | `id, ticker, direction, confidence∈[0,1], source, predicted_return/drawdown, risk_reward_ratio, expires_at, is_expired, metadata, news_article_id, created_at, updated_at` (`signals.py:29-48`) | |
| `SignalCreateRequest` | pydantic class | `ticker(6자), direction, confidence∈[0,1], source=COMPOSITE, predicted_drawdown<=0, risk_reward_ratio>0, …` (`signals.py:51-88`) | |
| `SignalDeleteResponse` | pydantic class | `id, deleted, message` (`signals.py:91-96`) | |
| `list_signals` | GET `""` | `(ticker?, min_confidence?, direction?, page, page_size) -> PaginatedResponse[SignalResponse]` (`signals.py:104-146`) | 빈 페이지 |
| `get_signal` | GET `/{signal_id}` | `(signal_id: UUID) -> SignalResponse` (`signals.py:149-162`) | 항상 404 |
| `create_signal` | POST `""` (201) | `(SignalCreateRequest) -> SignalResponse` (`signals.py:165-220`) | 엔티티 생성 후 미저장 반환 |
| `delete_signal` | DELETE `/{signal_id}` | `-> SignalDeleteResponse` (`signals.py:223-241`) | 항상 404 |

## 데이터 흐름
- **입력**: HTTP. 등록 `main.py:366`. 테스트 `tests/integration/test_api_signals.py`.
- **처리**: `create_signal` → `TradingSignal(ticker=Ticker(value=request.ticker.upper()), confidence=Confidence(value=…), …)`(`signals.py:188-199`) → 응답 스키마로 복사.
- **출력/부작용**: 없음(DB 저장 주석 처리, `signals.py:201-203`).
- **외부 의존**: `fastapi`, `pydantic`, `domain.entities.signal`, `domain.value_objects`.

## 상태·동시성
없음.

## 에러 처리
요청 스키마 검증은 FastAPI 422. `create_signal` 안에서 `Ticker`·`Confidence`·`TradingSignal` 생성 중 나는 pydantic `ValidationError` 는 잡지 않는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `signals.py:184-220` | 201 Created 를 돌려주지만 저장하지 않아 직후 `GET /{id}` 가 404 다. 호출자에게 생성 성공으로 보인다 | 저장을 구현하거나 501 을 돌려준다 |
| 2 | Low | `signals.py:54-56`, `189` | 요청 스키마는 길이 6 만 검사하고, `Ticker` 의 6자리 숫자 검사(`src/daytrade_it/domain/value_objects/ticker.py:30-31`)는 엔드포인트 본문에서 실행된다. `"ABCDEF"` 같은 값은 처리되지 않은 pydantic `ValidationError` 로 500 이 된다(`routers/news.py:193-199`·`routers/portfolio.py:317-323` 은 400 으로 변환). `.upper()` 도 숫자 코드에는 무의미하다 | 스키마에 `pattern=r"^\d{6}$"` 을 두거나 400 으로 변환한다 |
| 3 | Low | `signals.py:113-118` | `list_signals` 의 `ticker` 도 형식 검사 없음 | 위와 같음 |
| 4 | Low | `signals.py:47-48` | pydantic v2 에서 deprecated 인 `class Config` | `model_config = ConfigDict(from_attributes=True)` |

## 테스트
`tests/integration/test_api_signals.py`(17건: 생성 201, 길이·빈값·confidence·direction 422, 단건 404·UUID 422 등). 비어 있는 시나리오: 비숫자 6자 티커(#2), 만료 시각 처리, 생성 후 조회 일관성.

## 관련
- [`../main.py`](../main.py.md), [`../schemas.py`](../schemas.py.md)
- `../../../../../../../src/daytrade_it/domain/entities/signal.py`
