# `src/daytrade_it/interfaces/api/schemas.py`

> 기준 커밋 `a5f240c` · 108줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
FastAPI 응답·요청에 공용으로 쓰는 pydantic 스키마 4개(헬스, 오류, 페이지 파라미터, 제네릭 페이지 응답)를 정의한다. gpt-quant-v2 레거시 API 의 일부다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `HealthResponse` | pydantic class | `status, version, timestamp, database="unknown", redis="unknown"` (`schemas.py:13-28`) | `/health` 응답 |
| `ErrorResponse` | pydantic class | `error_code, message, details: dict\|None, timestamp, correlation_id` (`schemas.py:31-50`) | 예외 처리기 공통 본문 |
| `PaginationParams` | pydantic class | `page>=1, 1<=page_size<=100`, 속성 `offset`, `limit` (`schemas.py:53-76`) | 페이지 파라미터(사용처 없음) |
| `PaginatedResponse[T]` | 제네릭 pydantic class | `items, total, page, page_size, total_pages, has_next, has_previous`, `create(items, total, page, page_size)` (`schemas.py:79-108`) | 목록 응답 래퍼 |

## 데이터 흐름
- **입력**: `main.py:18`(`ErrorResponse`, `HealthResponse`), 라우터들의 `PaginatedResponse`(`routers/news.py:19`, `routers/portfolio.py:18`, `routers/signals.py:19`, `routers/trades.py:19`), `api/__init__.py:31-36`.
- **처리**: `PaginatedResponse.create` 가 `total_pages = ceil(total/page_size)`(total 0 이면 0), `has_next = page < total_pages`, `has_previous = page > 1` 을 계산(`schemas.py:99-108`).
- **출력/부작용**: 없음(순수 데이터 모델).
- **외부 의존**: `pydantic`.

## 상태·동시성
없음.

## 에러 처리
pydantic 검증 오류만(`PaginationParams` 범위). `PaginatedResponse.create` 는 `page_size=0` 이면 0 으로 나누기 — 호출자 라우터가 `ge=1` 로 막는다(`routers/signals.py:130` 등).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `schemas.py:53-76` | `PaginationParams` 는 재수출만 되고 어떤 라우터도 쓰지 않는다(Grep: `api/__init__.py` 외 0건). 라우터는 `page`·`page_size` 를 각자 `Query` 로 중복 선언한다 | 라우터에서 `Depends(PaginationParams)` 로 통일하거나 지운다 |
| 2 | Low | `schemas.py:99-108` | `total=0` 이고 `page=1` 일 때 `has_previous=False`, `page>1` 이면 페이지 범위를 넘어도 `has_previous=True` 를 낸다. 범위 밖 페이지 검사 없음 | 범위 밖 페이지는 404 또는 마지막 페이지로 정규화한다 |

## 테스트
통합 테스트의 목록 엔드포인트 응답(`tests/integration/test_api_*.py`)이 `PaginatedResponse` 형태를 간접 검증한다. `create` 의 경계값 단위 테스트는 없다.

## 관련
- [`main.py`](main.py.md), [`routers/signals.py`](routers/signals.py.md)
