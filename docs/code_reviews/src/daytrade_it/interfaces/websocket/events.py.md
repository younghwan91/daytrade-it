# `src/daytrade_it/interfaces/websocket/events.py`

> 기준 커밋 `a5f240c` · 275줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
Redis pub/sub 도메인 이벤트를 받아 WebSocket 채널로 다시 뿌리는 브리지다. `gptquant.events.signal_*`·`trade_*`·`price_*` 패턴을 `psubscribe` 하고(`events.py:23-27`, `93-94`), 채널 이름에서 이벤트 종류를 뽑아 `signals:all`·`signals:{ticker}` 같은 WebSocket 채널로 `ConnectionManager.broadcast` 한다(`events.py:144-188`). gpt-quant-v2 유래이며 `EventBridge`·`create_event_bridge` 를 호출하는 코드가 저장소에 없다(Grep 결과 패키지 내부뿐). 발행 측 `EventPublisher`(`infrastructure/messaging/event_publisher.py`)도 생성하는 코드가 없다. 미사용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `REDIS_EVENT_PATTERNS` | 상수 | 3개 패턴 | (`events.py:23-27`) |
| `EVENT_TO_CHANNEL_MAP` | 상수 | 이벤트명 → `signals`/`trades`/`prices` | (`events.py:30-39`) |
| `EventBridge` | 클래스 | `__init__(manager, redis_client)` | (`events.py:42-71`) |
| `EventBridge.start` | async 메서드 | `() -> None` | 패턴 구독 후 리슨 태스크 생성 (`events.py:78-107`) |
| `EventBridge.stop` | async 메서드 | `() -> None` | 태스크 취소, 구독 해제, pubsub 닫기 (`events.py:109-123`) |
| `EventBridge.is_running` | 속성 | `-> bool` | (`events.py:73-76`) |
| `create_event_bridge` | async 함수 | `(manager, redis_client) -> EventBridge` | 생성 후 `start` (`events.py:259-275`) |

## 데이터 흐름
- **입력**: 호출자 없음. 의도된 입력은 Redis 채널 `gptquant.events.<snake_case 이벤트명>` 의 JSON 문자열. 발행 규칙은 `event_publisher.py:50-64`(클래스명 CamelCase → snake_case). 현행 이벤트 클래스는 `SignalGenerated`·`TradeExecuted`·`TradeClosed`·`PositionUpdated` 등(`domain/events/trading_events.py:17-164`)이라 채널은 `signal_generated`·`trade_executed` 등이 된다.
- **처리**: `_listen_loop` 가 `pubsub.listen()` 을 돌며 `pmessage` 만 처리(`events.py:125-133`) → `_handle_event` 가 bytes 디코드·`json.loads`(`:151-166`) → `_map_event_to_channels`: 맵 조회, 실패 시 접두어(`signal`/`trade`/`price`)로 대체, `…:all` 과 `…:{ticker|symbol}` 채널 생성(`:190-231`) → `_create_ws_message` 로 `{event_type, event_id, occurred_at, payload}` 생성(`:233-256`) → 채널마다 `manager.broadcast`(`:179-185`).
- **출력/부작용**: WebSocket 송신(매니저 경유), 로그.
- **외부 의존**: `redis.asyncio`.

## 상태·동시성
`_pubsub`, `_running`, `_listen_task` 가변 필드. 리슨은 단일 asyncio 태스크다. `broadcast` 를 이벤트마다 순차 await 하므로 느린 클라이언트가 이벤트 처리 전체를 늦춘다.

## 에러 처리
`start` 는 `RedisError` 를 로그 후 다시 던진다(`events.py:104-107`). 리슨 루프는 `CancelledError`·`RedisError`·기타 예외를 잡아 로그만 남기고 `_running=False` 로 끝난다(`events.py:135-142`). 재연결·백오프 없음. `_handle_event` 는 모든 예외를 삼킨다(`events.py:187-188`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `events.py:135-142` | Redis 연결이 끊기면 리슨 태스크가 로그만 남기고 종료되며 재연결하지 않는다. 이후 이벤트가 조용히 끊긴다(외부에는 `is_running` 만 바뀜). | 백오프 재연결 루프를 두거나 상위에서 감시한다. |
| 2 | Low | `events.py:30-39`, `events.py:23-27` | 맵 키(`signal_created`, `trade_opened` 등)는 현행 이벤트명(`signal_generated`, `trade_executed`)과 거의 맞지 않아 접두어 대체(`events.py:213-218`)에 기대고 있다. `news_analyzed`·`position_updated`·`risk_limit_breached` 는 구독 패턴 밖이라 전달되지 않는다. 또 `handlers/news_analysis.py:176`·`signal_generation.py:222`·`trade_execution.py:239` 는 `news.analyzed`·`signals.{ticker}`·`trades.{ticker}` 로 발행해 이 브리지와 이름 체계가 다르다. | 패키지를 살릴 거면 이벤트명 목록을 `trading_events.py` 에서 생성한다. |
| 3 | Low | `events.py:163`, `events.py:227` | `json.loads` 결과가 dict 가 아니면(`[]`, 숫자) `.get` 에서 `AttributeError` 가 나고 바깥 `except Exception` 이 삼킨다. 로그는 "Error handling Redis event" 로 원인이 흐려진다. | `isinstance(event_data, dict)` 검사 후 경고. |
| 4 | Low | `events.py:89-107` | `psubscribe` 도중 실패하면 만든 `_pubsub` 를 닫지 않고 예외를 던진다. | 실패 경로에서 `aclose()`. |
| 5 | Low | `events.py:251-256` | 이벤트 원문 전체를 `payload` 로 그대로 보낸다. 라우터에 인증이 없으므로(`router.py:55-81`) 익명 클라이언트가 모든 필드를 받는다. | 채널별 공개 필드만 골라 보낸다. |

## 테스트
이 모듈을 import 하는 테스트가 없다. 채널 매핑, 잘못된 JSON, Redis 끊김 시나리오가 비어 있다.

## 관련
- [`manager.py`](manager.py.md), [`__init__.py`](__init__.py.md)
- `src/daytrade_it/infrastructure/messaging/event_publisher.py`, `src/daytrade_it/infrastructure/messaging/event_subscriber.py`
- `src/daytrade_it/domain/events/trading_events.py`
