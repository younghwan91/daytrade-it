# `src/daytrade_it/interfaces/websocket/__init__.py`

> 기준 커밋 `a5f240c` · 45줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
WebSocket 실시간 알림 패키지의 재수출 파일이다. `ConnectionManager`·`WebSocketMessageHandler`·`EventBridge`·`router` 등을 묶어 내보내고, 지원 채널(`signals:*`·`trades:*`·`prices:*`)을 docstring 에 적는다(`__init__.py:1-20`). gpt-quant-v2 유래(이력 `62fdab8` 하나)다. 저장소에서 이 패키지를 import 하는 코드가 없다(Grep `interfaces.websocket` 결과 패키지 내부뿐). FastAPI 앱(`interfaces/api/main.py:364-369`)은 이 `router` 를 `include_router` 하지 않으며, OpenAPI 태그 설명(`main.py:113-114`)과 문서 문구(`main.py:153`, `main.py:167` "5 concurrent connections per user")만 남아 있다. 패키지 전체가 미사용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ConnectionManager` | 재수출 | — | `manager.py` |
| `EventBridge`, `create_event_bridge` | 재수출 | — | `events.py` |
| `WebSocketMessageHandler`, `handle_subscription`, `handle_unsubscription` | 재수출 | — | `handlers.py` |
| `router`, `get_manager`, `set_manager` | 재수출 | — | `router.py` |

## 데이터 흐름
- **입력**: import 하는 곳 없음.
- **처리**: 하위 모듈 import 만 한다(`__init__.py:22-33`). 이때 `fastapi`, `redis.asyncio` 가 로드된다.
- **출력/부작용**: 없음.
- **외부 의존**: `fastapi`, `redis`(하위 모듈 경유).

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | 패키지 전체, `interfaces/api/main.py:113-114`, `main.py:153`, `main.py:167` | 라우터가 앱에 붙지 않았고 이벤트 발행기(`infrastructure/messaging/event_publisher.py` 의 `EventPublisher`)도 생성하는 코드가 없다. 그런데 API 문서·OpenAPI 태그는 WebSocket 지원과 사용자당 동시 5연결 제한을 광고한다(제한 구현도 없음). | 패키지를 지우거나, 남길 거면 API 문서의 WebSocket 문구를 "미구현" 으로 고친다. |

## 테스트
이 패키지를 import 하는 테스트가 없다.

## 관련
- [`manager.py`](manager.py.md), [`handlers.py`](handlers.py.md), [`router.py`](router.py.md), [`events.py`](events.py.md)
- `src/daytrade_it/interfaces/api/main.py`, `docs/api/README.md`
