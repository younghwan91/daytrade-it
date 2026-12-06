# `src/daytrade_it/infrastructure/messaging/event_publisher.py`

> 기준 커밋 `a5f240c` · 187줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
`DomainEvent` 를 JSON 으로 직렬화해 Redis pub/sub 채널 `gptquant.events.<snake_case 이벤트명>` 에 발행한다(`event_publisher.py:28-187`). `docs/adr/003-event-driven.md:25-37` 의 Redis 이벤트 버스를 구현하려던 gpt-quant-v2 레거시이며 런타임 호출자가 없다. 현재 이벤트 전달은 프로세스 내 버스(`application/bus.py`)가 맡는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `CHANNEL_PREFIX` | const | `"gptquant.events"` (`:21`) | `event_subscriber.py:22` 에 중복 정의 |
| `EventPublishError` | exception | `Exception` 하위 (`:24`) | |
| `EventPublisher` | class | `EventPublisher(redis_client)` (`:41-48`) | |
| `publish` | async | `(event: DomainEvent) -> int` (`:78-107`) | 수신 구독자 수 |
| `publish_batch` | async | `(events: list[DomainEvent]) -> dict[str, int]` (`:109-152`) | 비트랜잭션 파이프라인 |
| `publish_to_channel` | async | `(channel: str, event) -> int` (`:154-187`) | 명명 규칙 우회 |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `EventPublisher` — 패키지 내부뿐). `DomainEvent`(`domain/events/base.py:15`)의 `event_type`(기본값은 클래스명, `base.py:44-45`)·`event_id`·`to_dict()`(`base.py:56-59`).
- **처리**: `_get_channel_name`(`:50-64`)이 정규식 `(?<!^)(?=[A-Z])` 로 CamelCase 를 snake_case 로 바꾼다 → `_serialize_event` = `json.dumps(event.to_dict(), default=str)`(`:66-76`) → `client.publish`(`:96`) 또는 파이프라인 `pipe.publish` 누적 후 `execute`(`:131-137`).
- **출력/부작용**: Redis PUBLISH. DEBUG/INFO 로그. pub/sub 이라 구독자가 없으면 메시지는 사라진다(내구성 없음).
- **외부 의존**: `RedisClient`, `redis.asyncio`.

## 상태·동시성
가변 상태 없음. 파이프라인은 `transaction=False`(`:131`)라 배치 일부만 발행될 수 있다.

## 에러 처리
`RedisError` 만 `EventPublishError` 로 감싼다(`:105-107`, `:150-152`, `:185-187`). 직렬화는 `try` 밖(`:92`) 또는 안(`:134`)에서 일어나며 `to_dict()` 실패는 감싸지 않고 그대로 올라간다. 재시도 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `event_publisher.py:63` | 연속 대문자 약어가 글자마다 쪼개진다(예: `ETFRebalanced` → `e_t_f_rebalanced`). 구독자도 같은 함수를 써서 지금은 일치하지만, 외부 소비자가 채널명을 추정하면 어긋난다. | 채널명은 이벤트 클래스에 명시 상수로 둔다. |
| 2 | Low | `event_publisher.py:50-64` / `event_subscriber.py:58-71` | 채널명 생성 로직과 `CHANNEL_PREFIX` 가 두 파일에 복붙돼 있다. 한쪽만 바뀌면 발행·구독이 조용히 갈라진다. | 공용 함수 하나로 합친다. |
| 3 | Low | 파일 전체 | 런타임 미사용 레거시, 무시험. | 삭제 여부 결정. |

## 테스트
없음. 채널명 변환, 배치 부분 실패 시나리오가 비어 있다.

## 관련
- [`event_subscriber.py`](event_subscriber.py.md), [`redis_client.py`](redis_client.py.md)
- `src/daytrade_it/domain/events/base.py` (`DomainEvent`)
- [`docs/adr/003-event-driven.md`](../../../../../adr/003-event-driven.md)
