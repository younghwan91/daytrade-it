# `src/daytrade_it/infrastructure/messaging/__init__.py`

> 기준 커밋 `a5f240c` · 47줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
Redis 기반 메시징 패키지(`RedisClient`·`EventPublisher`·`EventSubscriber`·`SignalQueue`·`Cache`)의 공개 이름을 다시 내보내는 패키지 진입점이다(`__init__.py:10-47`). 패키지 전체가 미국 시스템 gpt-quant-v2 에서 온 레거시다. 키 접두사가 `gptquant:`·`gptquant.events` 이고(`cache.py:20`, `event_publisher.py:21`, `signal_queue.py:22-23`), `src/`·`scripts/`·`tests/` 어디에서도 이 패키지를 런타임에 임포트하지 않는다(Grep `infrastructure.messaging` 결과 패키지 자신과 아래 TYPE_CHECKING 3건뿐).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `RedisClient` | class | `RedisClient(settings: RedisSettings)` | 비동기 커넥션 풀 래퍼 (`redis_client.py`) |
| `RedisConnectionError` | exception | `Exception` 하위 | 연결 실패 |
| `EventPublisher` | class | `EventPublisher(redis_client)` | 도메인 이벤트 pub/sub 발행 |
| `EventPublishError` | exception | `Exception` 하위 | 발행 실패 |
| `EventSubscriber` | class | `EventSubscriber(redis_client)` | 채널·패턴 구독, 핸들러 디스패치 |
| `EventSubscriptionError` | exception | `Exception` 하위 | 구독 실패 |
| `SignalQueue` | class | `SignalQueue(redis_client, queue_key=…, priority_key=…)` | Redis 리스트/정렬집합 신호 큐 |
| `SignalQueueError` | exception | `Exception` 하위 | 큐 조작 실패 |
| `Cache` | class | `Cache(redis_client, prefix=…, default_ttl=3600)` | JSON 직렬화 KV 캐시 |
| `CacheError` | exception | `Exception` 하위 | 캐시 조작 실패 |

## 데이터 흐름
- **입력**: 런타임 호출자 없음. `application/handlers/signal_generation.py:29`, `application/handlers/trade_execution.py:25`, `application/handlers/news_analysis.py:39` 가 `TYPE_CHECKING` 블록에서 `daytrade_it.infrastructure.messaging.redis_pubsub.RedisPubSub` 를 임포트하지만 `redis_pubsub` 모듈은 이 패키지에 없다(디렉터리 목록: `__init__.py`, `cache.py`, `event_publisher.py`, `event_subscriber.py`, `redis_client.py`, `signal_queue.py`).
- **처리**: 하위 모듈 임포트만 한다. 임포트 시 `redis.asyncio` 가 로드된다(`redis_client.py:14`).
- **출력/부작용**: 없음.
- **외부 의존**: `redis`(redis-py asyncio).

## 상태·동시성
없음.

## 에러 처리
없음. 다시 내보내는 예외 5종은 모두 `Exception` 을 직접 상속하며 `shared/errors` 의 `GptQuantError` 계층에 속하지 않는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:12` | `CacheError` 가 `shared/errors/exceptions.py:289` 의 `CacheError`(GPTQ-410)와 이름이 같고 다른 클래스다. 두 곳을 함께 임포트하면 한쪽이 가려진다. | 패키지를 지우거나, 남길 거면 `shared.errors.CacheError` 를 상속하게 한다. |
| 2 | Low | `__init__.py:1-8` | 패키지 전체가 런타임 미사용 레거시이고, 핸들러 3곳의 타입 힌트는 존재하지 않는 `redis_pubsub` 모듈을 가리킨다. 문서(`docs/adr/003-event-driven.md:25-37`)는 Redis 이벤트 버스를 현행 설계처럼 서술한다. | 사용 계획이 없으면 패키지 삭제, 핸들러의 `RedisPubSub` 힌트를 `EventPublisher` 로 고치거나 제거한다. |

## 테스트
이 패키지를 임포트하는 테스트가 없다(Grep `messaging` in `tests/`: 관련 없음). 전 모듈이 무시험이다.

## 관련
- [`cache.py`](cache.py.md), [`event_publisher.py`](event_publisher.py.md), [`event_subscriber.py`](event_subscriber.py.md), [`redis_client.py`](redis_client.py.md), [`signal_queue.py`](signal_queue.py.md)
- [`docs/adr/003-event-driven.md`](../../../../../adr/003-event-driven.md)
- [`shared/errors/exceptions.py`](../../shared/errors/exceptions.py.md)
