# `src/daytrade_it/interfaces/websocket/router.py`

> 기준 커밋 `a5f240c` · 239줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
FastAPI `APIRouter` 로 `/ws` WebSocket 엔드포인트와 `/ws/stats` GET 을 정의한다(`router.py:24`, `118-222`, `225-239`). 모듈 전역 `ConnectionManager`·`WebSocketMessageHandler` 싱글턴을 지연 생성한다(`router.py:26-52`). 인증은 자리표시자다(`router.py:55-115`). gpt-quant-v2 유래이며, `interfaces/api/main.py:364-369` 가 이 라우터를 `include_router` 하지 않아 엔드포인트가 노출되지 않는다. 미사용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | `tags=["websocket"]` | (`router.py:24`) |
| `get_manager` | 함수 | `() -> ConnectionManager` | 없으면 생성 (`router.py:32-37`) |
| `get_handler` | 함수 | `() -> WebSocketMessageHandler` | (`router.py:40-45`) |
| `set_manager` | 함수 | `(manager) -> None` | 앱 초기화용 교체 (`router.py:48-52`) |
| `authenticate_client` | async 함수 | `(websocket, token) -> str | None` | 토큰 앞 8자로 ID 생성, 검증 없음 (`router.py:55-81`) |
| `wait_for_auth_message` | async 함수 | `(websocket, timeout=10.0) -> str | None` | 첫 메시지가 auth 면 ID 반환 (`router.py:84-115`) |
| `websocket_endpoint` | WS 엔드포인트 | `/ws?token=&client_id=` | 연결·인증·메시지 루프 (`router.py:118-222`) |
| `websocket_stats` | GET | `/ws/stats -> dict` | 연결 수·채널 목록 (`router.py:225-239`) |

## 데이터 흐름
- **입력**: 앱에 붙지 않아 호출자 없음. 의도된 입력은 쿼리 `token`·`client_id` 와 클라이언트 JSON 메시지.
- **처리**: ID 결정(토큰 → `user_<token[:8]>`, 아니면 `client_id`, 아니면 `anon_<uuid12>`, `router.py:155-163`) → `manager.connect`(`:171`) → 환영 메시지(`:174-180`) → 토큰·ID 가 없으면 최대 10초 첫 메시지를 auth 로 기다림(`:183-195`) → 무한 루프 `receive_json` → `handler.handle_message` → 응답 송신(`:198-215`) → 종료 시 `manager.disconnect`(`:221-222`).
- **출력/부작용**: WebSocket 송수신, 전역 `_manager`·`_handler`, 로그.
- **외부 의존**: `fastapi`.

## 상태·동시성
모듈 전역 싱글턴 `_manager`·`_handler`(`router.py:28-29`). `get_manager` 의 지연 생성은 단일 이벤트 루프에서만 안전하다. 연결마다 엔드포인트 코루틴 하나가 돈다.

## 에러 처리
루프 안에서 `ValueError`(잘못된 JSON)만 잡아 오류 응답(`router.py:208-215`). `WebSocketDisconnect`·기타 예외는 바깥에서 로그 후 `finally` 로 해제(`router.py:217-222`). `wait_for_auth_message` 는 모든 예외를 삼키고 None(`router.py:110-115`). `authenticate_client` 는 None 을 돌려주지 않으므로 `router.py:165-167` 의 4001 닫기 분기는 도달하지 않는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `router.py:183-189` | 첫 메시지로 인증하면 `manager.disconnect(resolved_client_id)` 가 소켓을 닫고(`manager.py:106-110`), 이어 `manager.connect(websocket, …)` 가 이미 닫힌 소켓에 `accept()` 를 다시 부른다(`manager.py:68`). 예외가 나 `router.py:219` 로 빠지고 연결이 끊긴다. 메시지 인증 경로는 항상 실패한다. | 소켓을 닫지 않고 색인만 옮기는 `rename(old_id, new_id)` 를 매니저에 두거나, 연결 등록 전에 인증을 끝낸다. |
| 2 | Medium | `router.py:155-163`, `router.py:74-78` | 인증이 없다. `client_id` 쿼리나 같은 앞 8자 토큰으로 남의 ID 를 그대로 쓸 수 있고, `manager.connect` 가 기존 연결을 1008 로 닫아(`manager.py:72-75`) 누구나 다른 클라이언트를 끊을 수 있다. 또 교체된 옛 연결의 `finally` 가 새 연결까지 닫는다(`router.py:222`, `manager.py` 리뷰 2번). 토큰 앞 8자가 ID 로 클라이언트에 반환되고 INFO 로그에 남는다(`manager.py:80-84`). | 실제 토큰 검증 후 서버가 ID 를 정한다. 클라이언트 지정 ID 는 받지 않는다. |
| 3 | Low | `router.py:98-108` | 토큰·ID 없이 연결한 클라이언트가 첫 메시지로 `subscribe` 를 보내면 `wait_for_auth_message` 가 그 메시지를 소비하고 버린다. 응답이 없어 클라이언트는 구독된 줄 안다. | auth 가 아닌 첫 메시지는 메인 루프에 넘긴다. |
| 4 | Low | `router.py:165-167` | `authenticate_client` 가 항상 문자열을 반환하므로 인증 실패 분기가 죽은 코드다. | 검증을 구현하거나 분기를 지운다. |
| 5 | Low | `router.py:225-239` | `/ws/stats` 가 인증 없이 활성 채널 이름(구독 중인 종목코드)을 노출한다. | 인증 뒤로 옮기거나 개수만 반환한다. |

## 테스트
이 모듈을 import 하는 테스트가 없다. 메시지 인증, 재연결, 잘못된 JSON, 첫 메시지 소비 시나리오가 비어 있다.

## 관련
- [`manager.py`](manager.py.md), [`handlers.py`](handlers.py.md), [`events.py`](events.py.md), [`__init__.py`](__init__.py.md)
- `src/daytrade_it/interfaces/api/main.py` (`include_router` 목록)
