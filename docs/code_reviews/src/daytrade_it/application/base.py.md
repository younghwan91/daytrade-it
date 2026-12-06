# `src/daytrade_it/application/base.py`

> 기준 커밋 `a5f240c` · 75줄 · 계층: application · 실매매 경로: 아니오

## 역할
CQRS 패턴의 기반 타입(`Command`·`Query` pydantic 모델, `CommandHandler`·`QueryHandler` 추상 클래스)을 정의한다. 미국 시스템 gpt-quant-v2 에서 넘어온 골격이며, git 이력은 이름 변경 커밋 `62fdab8`(krx-signal-engine → daytrade-it) 하나뿐이다. 실제로 이 타입을 쓰는 곳은 `application/commands/__init__.py:3`·`application/queries/__init__.py:3` 의 재수출과 `application/bus.py:7`·`application/middleware.py:11` 뿐이고, `application/handlers/*` 의 명령·핸들러는 이 클래스를 상속하지 않는다(`handlers/news_analysis.py:45`·`handlers/backtest.py:67` 등은 `@dataclass`). 실질적으로 미사용 골격이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Command` | pydantic `BaseModel` | `correlation_id: str = uuid4()` | 쓰기 명령 기반. `frozen=True` (`base.py:19-20`) |
| `Query` | pydantic `BaseModel` | 필드 없음 | 읽기 질의 기반. `frozen=True` (`base.py:29-30`) |
| `TCommand`·`TQuery`·`TResult` | `TypeVar` | — | 모듈 수준 TypeVar (`base.py:33-35`) |
| `CommandHandler[TCommand: Command, TResult]` | ABC (PEP 695 제네릭) | `async handle(command) -> TResult` | 명령 핸들러 추상 클래스 (`base.py:38-55`) |
| `QueryHandler[TQuery: Query, TResult]` | ABC (PEP 695 제네릭) | `async handle(query) -> TResult` | 질의 핸들러 추상 클래스 (`base.py:58-75`) |

## 데이터 흐름
- **입력**: 직접 호출자 없음. import 하는 곳은 `application/bus.py:7`, `application/middleware.py:11`, `application/commands/__init__.py:3`, `application/queries/__init__.py:3`.
- **처리**: 없음(타입 정의만).
- **출력/부작용**: 없음. `Command` 생성 시 `uuid4()` 로 `correlation_id` 를 만든다(`base.py:17`).
- **외부 의존**: `pydantic`.

## 상태·동시성
없음. 모델은 `frozen=True` 라 불변이다.

## 에러 처리
없음. 추상 메서드 본문은 `...` 이다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `base.py:19-20`, `base.py:29-30` | pydantic v1 식 `class Config` 를 쓴다. pydantic v2 에서는 `PydanticDeprecatedSince20` 경고가 나고 v3 에서 제거될 예정이다. | `model_config = ConfigDict(frozen=True)` 로 바꾼다. |
| 2 | Low | `base.py:33-35` vs `base.py:38`, `base.py:58` | 모듈 수준 `TCommand`·`TQuery`·`TResult` TypeVar 를 선언하고, 클래스는 PEP 695 문법으로 같은 이름의 타입 매개변수를 새로 선언한다. 모듈 수준 TypeVar 는 이 파일에서 쓰이지 않고 이름만 가린다. | 모듈 수준 TypeVar 를 지우거나 PEP 695 문법을 하나로 통일한다. |
| 3 | Low | 파일 전체 | `handlers/*` 의 명령은 `Command` 를 상속하지 않고(`handlers/backtest.py:67`, `handlers/trade_execution.py:34`), 핸들러도 `CommandHandler` 를 상속하지 않는다. CQRS 기반 타입이 실제 코드와 연결되지 않은 죽은 골격이다. | 쓸 계획이 없으면 `bus.py`·`middleware.py`·`container.py` 와 함께 정리 대상으로 표시한다. |

## 테스트
`tests/` 에서 `application.base`·`application.commands`·`application.queries` 를 import 하는 파일이 없다. 불변성(`frozen`)·`correlation_id` 자동 생성 시나리오가 비어 있다.

## 관련
- [`bus.py`](bus.py.md), [`middleware.py`](middleware.py.md), [`container.py`](container.py.md)
- `src/daytrade_it/application/commands/__init__.py`, `src/daytrade_it/application/queries/__init__.py`
- `docs/adr/001-clean-architecture.md`
