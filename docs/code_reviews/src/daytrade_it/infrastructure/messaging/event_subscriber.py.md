# `src/daytrade_it/infrastructure/messaging/event_subscriber.py`

> 기준 커밋 `a5f240c` · 280줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
Redis pub/sub 채널(`gptquant.events.*`)이나 패턴을 구독하고, 받은 JSON 메시지를 등록된 비동기 핸들러에 dict 로 넘긴다(`event_subscriber.py:31-280`). `event_publisher.py` 의 짝이며 gpt-quant-v2 레거시다. 런타임 호출자가 없다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `CHANNEL_PREFIX` | const | `"gptquant.events"` (`:22`) | |
| `EventHandler` | type alias | `Callable[[dict], Coroutine[..., None]]` (`:24`) | |
| `EventSubscriptionError` | exception | `Exception` 하위 (`:27`) | |
| `EventSubscriber` | class | `EventSubscriber(redis_client)` (`:45-56`) | |
| `subscribe` | async | `(event_types: list[str], handler)` (`:85-116`) | 채널 구독 + 핸들러 등록 |
| `subscribe_pattern` | async | `(pattern: str, handler)` (`:118-146`) | PSUBSCRIBE |
| `unsubscribe` | async | `(event_types)` (`:148-164`) | |
| `start` | async | `() -> None` (`:166-193`) | `listen()` 루프, 블로킹 |
| `start_background` | async | `() -> asyncio.Task` (`:195-203`) | |
| `stop` | async | `() -> None` (`:248-266`) | 태스크 취소, 구독 해제, 핸들러 비움 |
| `is_running` | property | `-> bool` (`:268-271`) | |
| `__aenter__`/`__aexit__` | async CM | (`:273-280`) | 종료 시 `stop()` |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `EventSubscriber` — 패키지 내부뿐). Redis 메시지 dict(`type`·`channel`·`pattern`·`data`).
- **처리**: `start` → `pubsub.listen()`(`:180`) → `type in ("message","pmessage")` 이면 `_handle_message`(`:184-185`) → 채널 디코드(`:214-216`) → `json.loads`(`:222`) → `self._handlers.get(channel, [])`(`:225`) → 패턴 키(`*`·`?` 포함)의 핸들러를 모두 덧붙임(`:228-230`) → 순서대로 `await handler(event_data)`(`:237-241`).
- **출력/부작용**: 핸들러 호출. Redis SUBSCRIBE/PSUBSCRIBE/UNSUBSCRIBE. INFO/WARNING/EXCEPTION 로그.
- **외부 의존**: `RedisClient`, `redis.asyncio`.

## 상태·동시성
`_pubsub`·`_handlers`(채널/패턴 → 핸들러 리스트)·`_running`·`_listen_task` 가변 상태(`:53-56`). 핸들러는 리스너 루프 안에서 순차 `await` 되므로 느린 핸들러가 이후 메시지 전체를 막는다. `stop()` 의 `_running=False` 는 다음 메시지가 올 때만 루프에서 확인되며(`:181-182`), 실제 종료는 태스크 취소(`:254-257`)에 의존한다.

## 에러 처리
- 핸들러 예외는 핸들러별로 로그만 남기고 삼킨다(`:240-241`). JSON 오류·기타 예외도 삼킨다(`:243-246`).
- `start` 는 `CancelledError` 를 로그만 남기고 다시 던지지 않는다(`:187-188`). 호출 태스크 입장에서는 취소가 정상 반환으로 보인다.
- `RedisError` 는 `EventSubscriptionError` 로 감싸 던진다(`:189-191`). 재연결·재구독 없음.
- `unsubscribe`·`stop` 은 Redis 예외를 감싸지 않는다(`:159`, `:260-262`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `event_subscriber.py:225-230` | `self._handlers.get(channel, [])` 가 저장된 리스트 자체를 돌려주고, 이어서 `handlers.extend(pattern_handlers)` 로 그 리스트를 제자리 수정한다. 직접 구독 채널과 패턴 구독이 함께 있으면 메시지마다 해당 채널의 핸들러 리스트에 패턴 핸들러가 영구히 누적돼, 호출 횟수가 메시지 수에 비례해 늘고 메모리가 샌다. 런타임 미사용이라 현재 영향은 없다. | `handlers = list(self._handlers.get(channel, []))` 로 복사한다. |
| 2 | Medium | `event_subscriber.py:228-230` | 패턴 핸들러를 패턴 일치 여부와 무관하게 모든 메시지에 붙인다(`fnmatch` 없음). 또 `message["pattern"]` 을 보지 않으므로, 같은 채널을 SUBSCRIBE 와 PSUBSCRIBE 로 동시에 받으면 Redis 가 `message`·`pmessage` 두 건을 보내 핸들러가 두 번 돈다. | `pmessage` 는 `message["pattern"]` 키로, `message` 는 채널 키로만 디스패치한다. |
| 3 | Low | `event_subscriber.py:187-188` | `CancelledError` 를 삼켜 취소 의미가 사라진다. | 로그 후 `raise`. |
| 4 | Low | `event_subscriber.py:180` | `listen()` 이 `socket_timeout`(기본 5초, `settings.py:155-160`)을 쓰는 풀에서 돌면 유휴 5초 뒤 `TimeoutError` 로 루프가 끝날 수 있다(redis-py 동작, 실행 미확인). | 구독용 연결은 `socket_timeout=None`. |
| 5 | Low | 파일 전체 | 런타임 미사용 레거시, 무시험. | 삭제 여부 결정. |

## 테스트
없음. 직접+패턴 혼합 구독, 핸들러 예외 격리, stop/취소 시나리오가 비어 있다.

## 관련
- [`event_publisher.py`](event_publisher.py.md), [`redis_client.py`](redis_client.py.md)
- [`docs/adr/003-event-driven.md`](../../../../../adr/003-event-driven.md)
