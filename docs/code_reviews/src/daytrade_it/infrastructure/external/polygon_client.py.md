# `src/daytrade_it/infrastructure/external/polygon_client.py`

> 기준 커밋 `a5f240c` · 978줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
Polygon.io(미국 시세 벤더) REST 클라이언트다: 종목 상세, 집계 봉, NBBO, 최근 체결, 스냅샷(`polygon_client.py:1-25`, `:727-922`). 미국 시스템 gpt-quant-v2 유래 레거시이며, 모듈 docstring 이 "앱에서 아무도 생성하지 않는다"고 명시한다(`:18-24`). Grep 으로도 `PolygonClient(` 생성 호출은 docstring 예시뿐이고(`:14`, `:493`), `application/handlers/signal_generation.py:28` 은 TYPE_CHECKING 임포트다. 한국 시세는 `quant_airflow_db_client.py` 가 대신한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `PolygonClientSettings` | Protocol | api_key, rate_limit, base_url, timeout | 제거된 설정 클래스 대체(`:48-59`) |
| `MarketType`, `TickerType` | StrEnum | | `:67-96` |
| `TickerDetails`, `Bar`, `Quote`, `Trade`, `DayData`, `MinuteData`, `PrevDayData`, `Snapshot` | Pydantic | Polygon 필드 별칭 | `:99-268` |
| `CacheBackend[T]`, `InMemoryCache`, `RedisCache` | 캐시 | `get/set/delete/clear` | `:276-411` |
| `RateLimiter` | dataclass | `max_requests=5, period_seconds=60.0`; `acquire()` | 토큰 버킷(`:419-474`) |
| `PolygonClient` | 클래스 | `(settings, *, cache, cache_ttl=300, use_redis=False, redis_url)`; `get_ticker_details`, `get_aggregates`, `get_last_quote`, `get_last_trade`, `get_previous_close`, `get_snapshot`, `clear_cache`, `health_check` | `:482-950` |

## 데이터 흐름
- **입력**: 런타임 호출자 없음. 패키지 `__init__.py:18-36` 이 재수출한다.
- **처리**: 공개 메서드 → `_request`(`:577-721`): 캐시 조회(GET, `:606-613`) → 토큰 버킷 1회 획득(`:616`) → 최대 3회 루프(`:622`): 429 면 `Retry-After`(기본 60초) 대기 후 재시도(`:627-636`), 400 이상이면 `PolygonAPIError`(`:639-647`), 본문 `status == "ERROR"` 면 `PolygonAPIError`(`:652-658`), 성공이면 캐시 저장(`:661-663`). 전송 예외는 1·2초 지수 백오프(`:710-714`).
- **출력/부작용**: DTO. 인메모리 또는 Redis(`redis://localhost:6379`, 접두 `polygon:`) 캐시 쓰기(`:349-411`).
- **외부 의존**: `httpx`, `pydantic`, 선택적 `redis.asyncio`(`:360`). Bearer 키 헤더(`:556`).

## 상태·동시성
- `InMemoryCache` 는 `asyncio.Lock` 으로 보호(`:317-346`), TTL 은 `time.monotonic` 기준(`:307-311`).
- `RateLimiter` 는 잠금 안에서 토큰을 계산하고 잠금 밖에서 잔다(`:445-466`).
- `PolygonClient._client` 지연 생성(`:549-560`), 자체 생성 Redis 캐시만 닫는다(`:538`, `:568-569`).

## 에러 처리
- 타임아웃: `httpx.Timeout(settings.timeout)`(`:554`).
- 재시도: 3회, 429 는 `Retry-After` 초 대기, 전송 오류(`TimeoutException`, `RequestError`)는 1초·2초 백오프(`:672-714`). 5xx 는 `:639-647` 에서 `PolygonAPIError` 로 던져져 `:707-708` 에서 그대로 재전파되므로 **재시도되지 않는다**.
- 소진 시 `PolygonAPIError("Max retries exceeded")`(`:716-721`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:639-647`, `:680-697` | 5xx 를 재시도하지 않는다. `raise_for_status()` 를 부르지 않으므로 `httpx.HTTPStatusError` 분기(`:680-697`)는 도달 불가 코드다. 문서의 "Retry logic with exponential backoff"(`:7`)와 다르다. 미사용 레거시. | 사용할 계획이 없으면 모듈 제거. 쓴다면 5xx 를 재시도 경로로 보낸다. |
| 2 | Low | `:628` | `int(Retry-After)` 는 HTTP-date 형식에서 `ValueError` 를 내고, 이 예외는 어떤 `except` 에도 걸리지 않는다. 마지막 시도의 429 는 최대 60초 자고 나서 실패한다(`:635-636`, `:716`). | 파싱 실패 시 기본값, 마지막 시도면 자지 않는다. |
| 3 | Low | `:616` | 토큰 버킷을 요청당 한 번만 획득하고 재시도는 우회한다. 또 대기 후 `max(0, tokens - 1)`(`:466`)이라 동시 대기자들이 모두 통과해 한도를 넘을 수 있다. | 재시도마다 `acquire`, 대기 후 토큰 재확인 루프. |
| 4 | Low | `:146`, `:169`, `:199`, `:267` | `datetime.fromtimestamp` 가 시간대 없는 로컬 시각을 만든다. | `tz=UTC` 지정. |

## 테스트
없음(Grep `PolygonClient` in `tests/`: 0건).

## 관련
- `./__init__.py.md`, `./quant_airflow_db_client.py.md`
- `../../application/handlers/signal_generation.py`
