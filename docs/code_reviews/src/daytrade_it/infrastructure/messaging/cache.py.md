# `src/daytrade_it/infrastructure/messaging/cache.py`

> 기준 커밋 `a5f240c` · 471줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
`RedisClient` 위에 JSON 직렬화·키 접두사·TTL 을 얹은 범용 KV 캐시다(`cache.py:28-471`). 기본 접두사가 `gptquant:cache`(`:20`)인 gpt-quant-v2 레거시이고 런타임 호출자가 없다. 실제로 쓰이는 Redis 캐시는 `infrastructure/external/polygon_client.py:352-401` 의 별도 구현이다(그것도 미국 Polygon 용 레거시).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DEFAULT_PREFIX` | const | `"gptquant:cache"` (`:20`) | 키 접두사 |
| `DEFAULT_TTL` | const | `3600` (`:21`) | 초 |
| `CacheError` | exception | `Exception` 하위 (`:24`) | 조작 실패 |
| `Cache` | class | `Cache(redis_client, prefix=DEFAULT_PREFIX, default_ttl=3600)` (`:42-58`) | |
| `get` | async | `(key) -> Any \| None` (`:96-127`) | 미스·역직렬화 실패 시 None |
| `set` | async | `(key, value, ttl=None) -> bool` (`:129-169`) | ttl None=기본, 0=무기한 |
| `delete` | async | `(key) -> bool` (`:171-194`) | |
| `exists` | async | `(key) -> bool` (`:196-217`) | |
| `ttl` | async | `(key) -> int \| None` (`:219-244`) | 키 없음 → None, 무기한 → -1 |
| `expire` | async | `(key, ttl) -> bool` (`:246-270`) | |
| `get_many` | async | `(keys) -> dict` (`:272-307`) | MGET, 미스 제외 |
| `set_many` | async | `(mapping, ttl=None) -> bool` (`:309-355`) | MULTI 파이프라인 MSET+EXPIRE |
| `delete_many` | async | `(keys) -> int` (`:357-383`) | |
| `clear_prefix` | async | `(pattern="*") -> int` (`:385-419`) | SCAN+DEL |
| `increment`/`decrement` | async | `(key, amount=1) -> int` (`:421-471`) | INCRBY/DECRBY |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `messaging.cache`·`Cache(` — 패키지 내부뿐). 값은 임의 JSON 직렬화 가능 객체, 키는 문자열.
- **처리**: `_make_key`(`:60-70`)로 `"{prefix}:{key}"` → `_serialize` = `json.dumps(default=str)`(`:72-82`) → Redis 명령. 읽기는 `json.loads`(`:84-94`). `decode_responses=True`(`redis_client.py:83`)를 전제로 문자열을 받는다.
- **출력/부작용**: Redis 키 `gptquant:cache:*` 쓰기·삭제. DEBUG/INFO 로그.
- **외부 의존**: `RedisClient`, `redis.asyncio`.

## 상태·동시성
인스턴스 상태는 설정값뿐이다(`:56-58`). `set_many` 는 `transaction=True` 파이프라인이라 MSET 과 EXPIRE 가 원자적이다(`:338-345`). `clear_prefix` 의 SCAN 루프(`:405-412`)는 원자적이지 않아 도중에 생긴 키를 놓칠 수 있다(SCAN 의미상 정상).

## 에러 처리
- `RedisError` → `CacheError` 로 감싸 다시 던진다(각 메서드 끝).
- `get`·`get_many` 는 `JSONDecodeError` 를 경고 로그로 삼키고 미스로 취급한다(`:122-124`, `:299-300`).
- `set`·`set_many` 는 직렬화 `TypeError`/`ValueError` 를 `CacheError` 로 감싼다(`:164-166`, `:350-352`). 단 `default=str` 때문에 대부분 객체는 예외 없이 문자열로 바뀐다.
- 재시도·백오프 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `cache.py:82` | `default=str` 로 `datetime`·`Decimal`·UUID 가 문자열로 저장되고 `get` 은 문자열을 돌려준다. 왕복 시 타입이 바뀐다. | 타입이 중요한 값은 호출자가 명시 직렬화하거나 pydantic 모델로 저장한다. |
| 2 | Low | `cache.py:227` vs `:238-240` | docstring 은 "-2 if not found" 라고 하지만 코드는 `None` 을 돌려준다. | docstring 을 코드에 맞춘다. |
| 3 | Low | `cache.py:24` | `shared/errors/exceptions.py:289` 의 `CacheError` 와 이름이 같은 별개 클래스다. | `shared.errors.CacheError` 재사용. |
| 4 | Low | 파일 전체 | 런타임 미사용 레거시, 무시험. | 삭제 또는 테스트 추가. |

## 테스트
없음. TTL 0/None 분기(`:150-159`), 역직렬화 실패 삼킴, `set_many` 원자성 시나리오가 비어 있다.

## 관련
- [`redis_client.py`](redis_client.py.md), [`__init__.py`](__init__.py.md)
- `src/daytrade_it/infrastructure/external/polygon_client.py:352-401` (중복된 별도 Redis 캐시)
- [`shared/errors/exceptions.py`](../../shared/errors/exceptions.py.md)
