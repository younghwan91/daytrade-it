# `src/daytrade_it/infrastructure/messaging/redis_client.py`

> 기준 커밋 `a5f240c` · 142줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
`RedisSettings` 로 `redis.asyncio` 커넥션 풀과 클라이언트를 만들고 ping 으로 연결을 확인하는 얇은 래퍼다(`redis_client.py:27-142`). messaging 패키지의 다른 모듈(`Cache`·`EventPublisher`·`EventSubscriber`·`SignalQueue`)이 `.client` 로 이 객체를 공유한다. gpt-quant-v2 유래 레거시이며 런타임 호출자가 없다. API 서버는 이 클래스를 쓰지 않고 `redis.from_url` 을 직접 부른다(`interfaces/api/main.py:68-75`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `RedisConnectionError` | exception | `Exception` 하위 (`:23`) | 미연결 접근·연결 실패 |
| `RedisClient` | class | `__init__(settings: RedisSettings)` (`:41`) | 풀·클라이언트 보관 |
| `RedisClient.client` | property | `-> redis.Redis` (`:53-58`) | 미연결이면 `RedisConnectionError` |
| `RedisClient.is_connected` | property | `-> bool` (`:60-63`) | 내부 플래그 |
| `RedisClient.connect` | async method | `() -> None` (`:65-95`) | 풀 생성 + ping |
| `RedisClient.disconnect` | async method | `() -> None` (`:97-116`) | 클라이언트·풀 종료 |
| `RedisClient.health_check` | async method | `() -> bool` (`:118-133`) | 2초 제한 ping |
| `__aenter__`/`__aexit__` | async CM | (`:135-142`) | connect/disconnect |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `RedisClient` — 패키지 밖은 docstring 뿐). 설정은 `RedisSettings.url`·`max_connections`·`socket_timeout`·`socket_connect_timeout`(`shared/config/settings.py:145-166`).
- **처리**: `connect` → `ConnectionPool.from_url(url, max_connections, socket_timeout, socket_connect_timeout, decode_responses=True)`(`:78-84`) → `redis.Redis(connection_pool=…)`(`:85`) → `ping()`(`:88`) → `_connected=True`.
- **출력/부작용**: 네트워크(Redis TCP). 로그 `"Redis client connected to %s"` 에 URL 의 `@` 뒤만 남긴다(`:90`).
- **외부 의존**: `redis>=5.0.0`(`pyproject.toml:32`, redis.asyncio), 환경 변수 `GPTQ_REDIS_URL`·`GPTQ_REDIS_MAX_CONNECTIONS`·`GPTQ_REDIS_SOCKET_TIMEOUT`·`GPTQ_REDIS_SOCKET_CONNECT_TIMEOUT`(설정 경유).

## 상태·동시성
`_pool`·`_client`·`_connected` 가변 상태(`:48-51`). 락이 없어 두 코루틴이 동시에 `connect()` 를 부르면 `_connected` 확인(`:72`)과 설정(`:89`) 사이에 풀이 두 번 만들어지고 먼저 만든 풀이 버려진다. 풀 자체는 redis-py 가 동시 사용을 처리한다.

## 에러 처리
- `connect`: `redis.RedisError` 만 잡아 `RedisConnectionError` 로 감싼다(`:92-95`). `OSError` 계열은 redis-py 가 `ConnectionError`(RedisError 하위)로 바꾸므로 대부분 잡힌다.
- `disconnect`: `RedisError` 를 경고 로그로 삼킨다(`:115-116`).
- `health_check`: `RedisError`·`TimeoutError` 를 `False` 로 삼킨다(`:131-133`). 재시도·백오프 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `redis_client.py:92-95` | ping 실패 시 `_pool`·`_client` 를 지우지 않는다. 이후 `client` 프로퍼티(`:56`)는 `_client is None` 만 보므로 미연결 상태에서도 클라이언트를 돌려준다. 생성된 풀도 닫히지 않는다. | 실패 분기에서 `await self._pool.disconnect()` 후 둘 다 `None` 으로, `client` 는 `_connected` 로 판정한다. |
| 2 | Low | `redis_client.py:104-116` | `aclose()` 가 `RedisError` 를 던지면 `_connected` 가 `True` 로 남아 재호출 시 같은 경로를 탄다. | 상태 초기화를 `finally` 로 옮긴다. |
| 3 | Low | `redis_client.py:81` | `socket_timeout`(기본 5초, `settings.py:155-160`)이 풀 전체에 걸려, 이 클라이언트를 쓰는 블로킹 명령(`signal_queue.py:151` BLPOP, `:306` BZPOPMAX, `event_subscriber.py:180` listen)이 5초 이상 기다리면 `TimeoutError` 가 난다(redis-py 동작, 실행 미확인). | 블로킹 용도 클라이언트는 `socket_timeout=None` 인 별도 풀을 쓴다. |
| 4 | Low | 파일 전체 | 런타임 미사용 레거시. | 패키지 삭제 여부를 결정한다. |

## 테스트
없음(`tests/` 에 `RedisClient` 임포트 없음). 연결 실패 후 상태, 중복 connect, health_check 타임아웃 시나리오가 비어 있다.

## 관련
- [`__init__.py`](__init__.py.md), [`cache.py`](cache.py.md), [`signal_queue.py`](signal_queue.py.md), [`event_subscriber.py`](event_subscriber.py.md)
- [`shared/config/settings.py`](../../shared/config/settings.py.md) (`RedisSettings`)
- `src/daytrade_it/interfaces/api/main.py:64-75` (실제 API 서버의 Redis 연결)
