# `src/daytrade_it/infrastructure/external/tiingo_client.py`

> 기준 커밋 `a5f240c` · 677줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
Tiingo News API(미국 뉴스 벤더) 비동기 클라이언트다: 티커별 뉴스, 클라이언트 측 검색, 오프셋 페이지네이션, 세션 내 중복 제거, 도메인 `NewsArticle` 변환(`tiingo_client.py:1-5`, `:139-677`). 미국 시스템 gpt-quant-v2 유래 레거시이며 한국 뉴스는 `TossNewsClient`/`DartClient` 가 대체했다고 모듈이 명시한다(`:28-36`). 키 기본값이 빈 문자열이라(`:180`) 설정 없이 생성은 되지만 실제 호출은 인증 실패한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TIINGO_NAMESPACE` | 상수 | `UUID` | uuid5 네임스페이스(`:39`). 값은 RFC 4122 의 DNS 네임스페이스와 같다 |
| `NewsItem` | Pydantic | id, title, description, url, source, published_date, tickers, tags; `to_domain_entity()` | `:42-110` |
| `RateLimiter` | 클래스 | `(requests_per_minute)`; `acquire()` | 최소 간격 방식(`:113-136`) |
| `TiingoClient` | 클래스 | `(api_key=None, base_url=None, timeout=None, rate_limit=None, max_retries=3, initial_retry_delay=1.0)`; `get_news`, `get_news_for_ticker`, `search_news`, `get_news_paginated`, `get_news_as_articles`, `clear_seen_ids` | `:139-677` |

## 데이터 흐름
- **입력**: `src/daytrade_it/interfaces/mcp/tools.py:422`(DI 해석), `:556`(`get_news`), `src/daytrade_it/application/handlers/news_analysis.py:38`(TYPE_CHECKING), `:113`(`get_news`). 실매매 데몬은 쓰지 않는다.
- **처리**: `get_news`(`:396`) → `_request_with_retry`(`:234-378`): 시도마다 `RateLimiter.acquire`(`:258`) → GET `/tiingo/news` → 429/5xx 는 `TiingoAPIError` 를 던져 재시도, 4xx 는 즉시 전파(`:270-333`) → list 아니면 `[]`(`:317-324`) → `NewsItem.model_validate`(`:443`) → 선택적 dedup(`:445-446`, `:380-394`).
- **출력/부작용**: `NewsItem` 리스트 또는 도메인 기사. 인메모리 `_seen_ids` 갱신(`:190`).
- **외부 의존**: `httpx`, `pydantic`. 기본 base URL `https://api.tiingo.com`, 타임아웃 30초, 분당 50회(`:34-36`).

## 상태·동시성
- `_seen_ids` 집합이 무한히 커진다(`:190`).
- `RateLimiter.acquire` 는 잠금을 잡은 채 잔다(`:129-136`) — 동시 호출을 직렬화한다(의도된 최소 간격 방식).

## 에러 처리
- 타임아웃: `httpx.Timeout(30.0)`(`:214`).
- 재시도: `max_retries=3` 회, 대기 `initial_retry_delay × 2**attempt` = 1초·2초(`:360-369`). 대상: 429, 5xx, `TimeoutException`, `RequestError`(`:326-358`). 4xx 는 즉시 `TiingoAPIError`.
- 429 의 `Retry-After` 는 읽기만 하고 대기에 쓰지 않는다(`:272-277`).
- 소진 시 `TiingoAPIError("Request failed after N retries")`(`:372-378`).
- `NewsItem.model_validate` 의 `ValidationError` 는 감싸지 않는다(`:443`, `:542`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:610-635` | `deduplicate=True`(기본)로 페이지네이션하면 `offset += len(items)`(`:624`)가 중복 제거 **후** 개수라 실제 서버 오프셋보다 작아져 다음 페이지가 겹치고, 중복이 하나라도 빠지면 `len(items) < current_limit`(`:634`)로 조기 종료한다. 사용처가 있으면 Medium 이지만 레거시 미사용이다. `pages_fetched` 계산(`:640`)도 틀린다. | 오프셋은 원시 응답 개수로 올리고 dedup 은 마지막에 한 번 한다. |
| 2 | Low | `:272`, `:360-369` | 429 에서 `Retry-After` 를 무시하고 1초·2초 후 재시도한다. 또 `int(Retry-After)` 가 HTTP-date 형식이면 `ValueError` 가 잡히지 않고 샌다. | 파싱 실패 시 기본값, 대기는 `max(backoff, retry_after)`. |
| 3 | Low | `:499-503`, `:544-550` | docstring 은 "tags 로 거른다"고 하지만 `query` 는 제목·설명 부분 문자열 비교에만 쓰인다. 한 페이지(`limit`)만 받고 거르므로 결과가 limit 보다 훨씬 적을 수 있다. | 문서를 동작에 맞추거나 제거. |
| 4 | Low | `:180` | 키 기본값이 빈 문자열이라 `Authorization: Token ` 으로 요청해 401 이 난다. | 키가 없으면 생성 시 실패시키거나 모듈 제거. |

## 테스트
없음(Grep `TiingoClient` in `tests/`: 0건).

## 관련
- `./__init__.py.md`, `./toss_news_client.py.md`
- `../../interfaces/mcp/tools.py`, `../../application/handlers/news_analysis.py`
