# `src/daytrade_it/interfaces/websocket/manager.py`

> 기준 커밋 `a5f240c` · 324줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
WebSocket 연결과 채널 구독을 관리한다. `client_id` 별 소켓, 클라이언트→채널, 채널→클라이언트 두 방향 색인을 들고 구독·해제·브로드캐스트·개별 송신을 제공한다(`manager.py:24-48`). gpt-quant-v2 유래이며 사용처는 같은 패키지의 `router.py`·`handlers.py`·`events.py` 뿐이다. 패키지 라우터가 앱에 붙지 않아(`interfaces/api/main.py:364-369`) 실제로 돌지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ConnectionManager` | 클래스 | `__init__()` | (`manager.py:39-48`) |
| `active_connections` | 속성 | `-> int` | (`manager.py:50-53`) |
| `channels` | 속성 | `-> list[str]` | 구독자가 있는 채널 (`manager.py:55-58`) |
| `connect` | async | `(websocket, client_id) -> None` | `accept` 후 등록, 같은 ID 기존 연결은 1008 로 닫음 (`manager.py:60-84`) |
| `disconnect` | async | `(client_id) -> None` | 구독 정리, 소켓 닫기 (`manager.py:86-116`) |
| `subscribe` | async | `(client_id, channels) -> list[str]` | 미연결이면 `ValueError` (`manager.py:118-151`) |
| `unsubscribe` | async | `(client_id, channels) -> list[str]` | (`manager.py:153-185`) |
| `broadcast` | async | `(channel, message) -> int` | 봉투 `{channel, timestamp, data}` 로 송신, 실패 클라이언트 정리 (`manager.py:187-240`) |
| `send_personal` | async | `(client_id, message) -> bool` | `_personal` 채널 송신 (`manager.py:242-278`) |
| `get_client_subscriptions`·`get_channel_subscribers`·`is_connected` | 메서드 | — | 조회 (`manager.py:280-314`) |
| `close_all` | async | `() -> None` | 종료 시 전체 해제 (`manager.py:316-324`) |

## 데이터 흐름
- **입력**: `router.py:171`, `router.py:187-189`, `router.py:222`(연결/해제), `handlers.py:194`, `handlers.py:213`(구독), `events.py:180`(브로드캐스트). `send_personal`·`close_all` 호출자는 없다.
- **처리**: 상태 변경은 `asyncio.Lock` 안에서 한다(`manager.py:70`, `93`, `132`, `164`). `broadcast` 는 락 안에서 구독자 목록만 복사하고(`manager.py:198-199`) 락 밖에서 순차 `send_json`(`manager.py:214-218`), 실패한 클라이언트는 `disconnect`(`manager.py:231-232`).
- **출력/부작용**: WebSocket 송신·닫기, INFO/DEBUG 로그(`client_id` 포함).
- **외부 의존**: `fastapi.WebSocket`, `WebSocketDisconnect`.

## 상태·동시성
세 개의 가변 dict 와 `asyncio.Lock` 하나. `disconnect` 는 락을 잡은 채 `websocket.close()` 를 await 한다(`manager.py:108-110`). `connect` 도 락 안에서 이전 소켓 `close` 를 await 한다(`manager.py:74-75`). 송신은 락 밖이라 같은 소켓에 여러 `broadcast` 가 동시에 `send_json` 할 수 있다(Starlette 의 동시 송신 안전성은 (미확인)).

## 에러 처리
송신 예외는 모두 잡아 해당 클라이언트를 끊는다(`manager.py:220-228`, `268-278`). `close` 예외는 `contextlib.suppress(Exception)` 으로 삼킨다(`manager.py:74`, `109`). `subscribe` 는 미연결 시 `ValueError`(`manager.py:133-134`). 송신 타임아웃 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `manager.py:72-78` | 같은 `client_id` 로 재연결하면 `_client_subscriptions[client_id]` 만 빈 집합으로 바꾸고 `_channel_subscribers` 의 기존 항목은 지우지 않는다. 새 소켓이 예전 채널 브로드캐스트를 계속 받고, 클라이언트 쪽 구독 집합에는 없으므로 `unsubscribe`(`manager.py:171`)·`disconnect`(`manager.py:98-103`)로도 정리되지 않는다(채널 색인 누수). | 교체 전에 기존 구독을 `_channel_subscribers` 에서 제거한다(`disconnect` 의 정리 로직 재사용). |
| 2 | Medium | `manager.py:86-110` + `router.py:221-222` | `disconnect` 가 `client_id` 만으로 소켓을 찾는다. 재연결로 교체된 옛 연결의 엔드포인트가 끝나며 `finally` 에서 `disconnect(client_id)` 를 부르면 **새** 소켓이 닫힌다. 결과적으로 같은 ID 재연결은 두 연결이 모두 끊긴다. | `disconnect(client_id, websocket)` 처럼 소켓 동일성을 확인하고, 다르면 무시한다. |
| 3 | Low | `manager.py:214-218` | 구독자에게 순차로 보내며 송신 타임아웃이 없다. 느린 클라이언트 하나가 모든 채널·이벤트 처리를 막는다(`events.py:179-180` 도 순차 await). | 클라이언트별 송신 큐 또는 `asyncio.wait_for` 타임아웃. |
| 4 | Low | `manager.py:93-110`, `manager.py:70-75` | 락을 잡은 채 네트워크 `close()` 를 await 한다. 닫기가 늦으면 다른 구독·해제·브로드캐스트가 그동안 멈춘다. | 상태 정리만 락 안에서 하고 `close` 는 락 밖에서. |
| 5 | Low | `manager.py:137-144` | 구독 채널 수 상한이 없다. `handlers.py:113` 은 접두어 뒤 임의 문자열을 허용하므로 클라이언트가 임의 개수의 채널을 만들어 메모리를 키울 수 있다. | 클라이언트당 채널 수 상한. |

## 테스트
이 모듈을 import 하는 테스트가 없다. 재연결 교체, 송신 실패 정리, 동시 브로드캐스트 시나리오가 비어 있다.

## 관련
- [`router.py`](router.py.md), [`handlers.py`](handlers.py.md), [`events.py`](events.py.md), [`__init__.py`](__init__.py.md)
