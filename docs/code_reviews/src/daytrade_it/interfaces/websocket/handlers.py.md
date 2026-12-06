# `src/daytrade_it/interfaces/websocket/handlers.py`

> 기준 커밋 `a5f240c` · 310줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
WebSocket 수신 메시지(`subscribe`·`unsubscribe`·`ping`·`auth`)를 종류별로 나눠 처리하고 응답 dict 를 만든다(`handlers.py:64-164`). 채널 이름은 `signals:`·`trades:`·`prices:` 접두어로만 검증한다(`handlers.py:76-116`). gpt-quant-v2 유래이며 사용처는 `router.py:16`, `router.py:44`, `router.py:52`, `router.py:203` 뿐이다. 패키지 라우터가 앱에 붙지 않아 실제로 돌지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MessageType` | `StrEnum` | `subscribe`, `unsubscribe`, `ping`, `pong`, `auth`, `error`, `subscribed`, `unsubscribed` | (`handlers.py:23-33`) |
| `SubscribeMessage`·`UnsubscribeMessage` | pydantic | `type, channels: list[str]` | (`handlers.py:36-47`) |
| `PingMessage` | pydantic | `type, timestamp=None` | (`handlers.py:50-54`) |
| `AuthMessage` | pydantic | `type, token: str` | (`handlers.py:57-61`) |
| `WebSocketMessageHandler` | 클래스 | `__init__(manager)` | (`handlers.py:64-95`) |
| `WebSocketMessageHandler.handle_message` | async | `(client_id, message: dict) -> dict | None` | 라우팅 + 예외를 오류 응답으로 변환 (`handlers.py:118-164`) |
| `handle_subscription` | async 함수 | `(manager, client_id, channels) -> dict` | 편의 함수, 호출마다 핸들러 새로 생성 (`handlers.py:267-287`) |
| `handle_unsubscription` | async 함수 | `(manager, client_id, channels) -> dict` | (`handlers.py:290-310`) |

## 데이터 흐름
- **입력**: `router.py:203` 이 `receive_json()` 결과를 그대로 넘긴다. `handle_subscription`·`handle_unsubscription` 호출자는 없다.
- **처리**: `message.get("type", "").lower()`(`handlers.py:133`) → 종류별 pydantic 검증 → 구독은 채널 검증 후 `manager.subscribe`(`handlers.py:172-196`), 해제는 검증 없이 `manager.unsubscribe`(`handlers.py:211-213`), ping 은 `pong`(`handlers.py:221-232`), auth 는 비어 있지 않은 토큰이면 성공(`handlers.py:234-256`).
- **출력/부작용**: 응답 dict(`type`·`timestamp` 등), 매니저 구독 상태 변경, 로그.
- **외부 의존**: `pydantic`.

## 상태·동시성
`_manager` 참조만 보관한다. 무상태.

## 에러 처리
`ValidationError` 와 기타 예외를 잡아 `{"type": "error", "error": …}` 로 돌려준다(`handlers.py:152-164`). 기타 예외 메시지 원문을 클라이언트에 보낸다. `handlers.py:133` 은 `try` 밖이다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `handlers.py:234-256` | `auth` 메시지는 토큰 검증 없이 비어 있지 않으면 `auth_success` 를 돌려준다(TODO `handlers.py:246`). 또 `client_id` 를 바꾸지도, 인증 상태를 기록하지도 않으므로 성공 응답이 아무 효과가 없다. | 인증이 필요 없으면 메시지 종류를 없애고, 필요하면 실제 검증·상태 기록을 넣는다. |
| 2 | Low | `handlers.py:133` | `type` 이 문자열이 아니거나(`123`) 메시지가 dict 가 아니면(`[]`) `try` 밖에서 `AttributeError` 가 나 `router.py:219` 까지 올라가 연결이 끊긴다. | 첫 줄을 `try` 안으로 옮기고 `isinstance` 검사를 한다. |
| 3 | Low | `handlers.py:159-164` | 내부 예외 문자열을 그대로 클라이언트에 보낸다(`Internal error: {e!s}`). | 고정 메시지를 보내고 상세는 로그에만 남긴다. |
| 4 | Low | `handlers.py:108-114` | 접두어 뒤 임의 문자열을 허용한다(종목코드 형식·길이 검사 없음). `manager.py:137-144` 의 상한 부재와 겹쳐 채널 수가 무제한으로 늘 수 있다. | `^\d{6}$` 등 종목코드 형식과 개수 상한을 검사한다. |
| 5 | Low | `handlers.py:267-310` | 편의 함수 두 개는 호출자가 없다. | 지운다. |

## 테스트
이 모듈을 import 하는 테스트가 없다. 잘못된 메시지 형식, 무효 채널, 인증 메시지 시나리오가 비어 있다.

## 관련
- [`router.py`](router.py.md), [`manager.py`](manager.py.md), [`__init__.py`](__init__.py.md)
