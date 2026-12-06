# `src/daytrade_it/infrastructure/messaging/signal_queue.py`

> 기준 커밋 `a5f240c` · 416줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
`TradingSignal` 을 JSON 으로 Redis 에 넣고 빼는 큐다. FIFO 는 리스트(`gptquant:signals:queue`), 우선순위 큐는 신뢰도를 점수로 쓰는 정렬집합(`gptquant:signals:priority`)이다(`signal_queue.py:22-23`, `:30-416`). gpt-quant-v2 레거시이며 런타임 호출자가 없다. 실제 데몬은 신호를 큐 없이 같은 프로세스에서 바로 처리한다(`scripts/news_signal_poller.py`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `QUEUE_KEY`/`PRIORITY_QUEUE_KEY` | const | (`:22-23`) | Redis 키 |
| `SignalQueueError` | exception | `Exception` 하위 (`:26`) | |
| `SignalQueue` | class | `(redis_client, queue_key=…, priority_key=…)` (`:44-60`) | |
| `push` | async | `(signal: TradingSignal) -> int` (`:87-109`) | RPUSH, 새 길이 |
| `pop` | async | `() -> dict \| None` (`:111-134`) | LPOP |
| `pop_blocking` | async | `(timeout: float = 0) -> dict \| None` (`:136-163`) | BLPOP, 0=무한 |
| `peek` | async | `() -> dict \| None` (`:165-186`) | LRANGE 0 0 |
| `length` | async | `() -> int` (`:188-204`) | LLEN |
| `clear` | async | `() -> int` (`:206-225`) | LLEN 후 DEL |
| `push_priority` | async | `(signal) -> int` (`:229-259`) | ZADD score=confidence |
| `pop_priority` | async | `() -> dict \| None` (`:261-286`) | ZPOPMAX |
| `pop_priority_blocking` | async | `(timeout=0) -> dict \| None` (`:288-318`) | BZPOPMAX |
| `peek_priority` | async | `(count=1) -> list[dict]` (`:320-342`) | ZREVRANGE |
| `priority_length` | async | `() -> int` (`:344-360`) | ZCARD |
| `clear_priority` | async | `() -> int` (`:362-381`) | ZCARD 후 DEL |
| `get_signals_by_confidence` | async | `(min_confidence: Decimal, max_confidence: Decimal \| None = None) -> list[dict]` (`:383-416`) | ZRANGEBYSCORE |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `SignalQueue` — 패키지 내부뿐). `TradingSignal`(`domain/entities/signal.py:32`)의 `model_dump(mode="json")`, `id`, `confidence.value`(float, `domain/value_objects/confidence.py:17`).
- **처리**: `_serialize_signal` = `json.dumps(signal.model_dump(mode="json"), default=str)`(`:62-73`) → RPUSH/ZADD. 꺼낼 때는 `json.loads` 로 **dict** 를 돌려준다(`:75-85`) — `TradingSignal` 로 복원하지 않는다.
- **출력/부작용**: Redis 키 2개 쓰기·삭제. DEBUG/INFO 로그.
- **외부 의존**: `RedisClient`, `redis.asyncio`.

## 상태·동시성
인스턴스 상태는 키 이름뿐이다. `clear`·`clear_priority` 는 길이 조회와 삭제가 따로라(`:218-219`, `:374-375`) 사이에 들어온 항목도 지워지고 반환값과 실제 삭제 수가 다를 수 있다. 우선순위 큐는 직렬화 문자열을 멤버로 쓰므로 필드가 완전히 같은 신호는 하나로 합쳐진다(`:249`).

## 에러 처리
`RedisError` 만 `SignalQueueError` 로 감싼다(각 메서드 끝). `json.loads` 실패(`JSONDecodeError`)는 감싸지 않고 그대로 올라간다(`:128`, `:157`, `:182`, `:280`, `:312`, `:338`, `:412`). 재시도 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `signal_queue.py:404` | `max_confidence if max_confidence else 1.0` 이라 `Decimal("0")` 이 거짓으로 취급돼 상한이 1.0 으로 바뀐다. | `if max_confidence is not None`. |
| 2 | Low | `signal_queue.py:136-163`, `:288-318` | `timeout=0`(무한 대기)이 기본인데 풀의 `socket_timeout` 기본 5초(`settings.py:155-160`, `redis_client.py:81`)가 먼저 걸려 `TimeoutError`(RedisError 하위) → `SignalQueueError` 가 될 수 있다(redis-py 동작, 실행 미확인). | 블로킹 소비자는 `socket_timeout=None` 클라이언트 사용. |
| 3 | Low | `signal_queue.py:111-134` 등 | `push` 는 `TradingSignal` 을 받고 `pop` 계열은 dict 를 돌려준다. 소비자가 매번 복원해야 하고 스키마 검증이 없다. | `TradingSignal.model_validate` 로 복원해 반환. |
| 4 | Low | 파일 전체 | 런타임 미사용 레거시, 무시험. | 삭제 여부 결정. |

## 테스트
없음. 우선순위 정렬, 동일 신호 중복 병합, 블로킹 타임아웃 시나리오가 비어 있다.

## 관련
- [`redis_client.py`](redis_client.py.md), [`__init__.py`](__init__.py.md)
- `src/daytrade_it/domain/entities/signal.py`, `src/daytrade_it/domain/value_objects/confidence.py`
