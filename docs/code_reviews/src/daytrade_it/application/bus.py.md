# `src/daytrade_it/application/bus.py`

> 기준 커밋 `a5f240c` · 267줄 · 계층: application · 실매매 경로: 아니오

## 역할
CQRS 의 `CommandBus`·`QueryBus` 를 정의한다. 메시지 타입별 핸들러를 등록해 두고 미들웨어 체인을 거쳐 실행한다. gpt-quant-v2 유래 골격이며(git 이력은 `62fdab8` 이름 변경 하나), 저장소 안에서 이 모듈을 import 하는 코드가 없다. `handlers/news_analysis.py:36` 은 존재하지 않는 `daytrade_it.application.cqrs.bus` 를 TYPE_CHECKING 으로 참조할 뿐 이 파일을 가리키지 않는다. 미사용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `CommandBus` | 클래스 | `register(command_type, handler) -> CommandBus` | 명령 타입당 핸들러 1개 등록, 중복 시 `ValueError` (`bus.py:37-64`) |
| `CommandBus.use` | 메서드 | `use(middleware) -> CommandBus` | 미들웨어 추가, 등록 순서대로 실행 (`bus.py:66-79`) |
| `CommandBus.execute` | async 메서드 | `execute(command) -> Any` | 핸들러 조회 → 체인 구성 → 실행, 미등록 시 `KeyError` (`bus.py:81-106`) |
| `CommandBus.is_registered` | 메서드 | `(command_type) -> bool` | (`bus.py:145-147`) |
| `QueryBus` | 클래스 | `register`/`use`/`execute`/`is_registered` | `CommandBus` 와 같은 구조 (`bus.py:150-267`) |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `CommandBus|QueryBus|application.bus` 결과 이 파일과 `news_analysis.py` 의 깨진 TYPE_CHECKING 참조뿐).
- **처리**: `execute` → `type(command)` 로 핸들러 조회(`bus.py:93-98`) → `final_handler` 클로저가 `handler.handle(cmd)` 호출(`bus.py:101-102`) → `_build_middleware_chain` 이 미들웨어를 역순으로 감싼다(`bus.py:116-129`, `bus.py:248-249`) → 체인 실행.
- **출력/부작용**: 핸들러 반환값. 등록·미들웨어 추가 시 DEBUG 로그.
- **외부 의존**: 표준 `logging`, `.base`, `.middleware`.

## 상태·동시성
`_handlers`·`_middleware` 는 인스턴스 가변 dict/list 다. 락이 없지만 등록은 기동 시 1회 쓰는 전제다. `execute` 는 호출마다 체인을 새로 만든다(캐시 없음).

## 에러 처리
중복 등록 `ValueError`(`bus.py:54-55`, `bus.py:187-188`), 미등록 `KeyError`(`bus.py:95-96`, `bus.py:228-229`). 핸들러·미들웨어 예외는 그대로 전파한다. 재시도·타임아웃 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `bus.py:117-126` | `CommandBus._build_middleware_chain` 루프 안에서 `create_handler` async 함수를 매 반복 정의하지만 호출하지 않는다. `next_handler = chain` 도 바로 아래 `_create_middleware_handler` 인자로만 쓰인다. `QueryBus` 쪽(`bus.py:248-249`)은 같은 일을 두 줄로 한다. | 죽은 코드를 지우고 `QueryBus` 와 같은 형태로 맞춘다. |
| 2 | Low | `bus.py:93-96` | 핸들러 조회가 `type(command)` 정확 일치라 `Command` 하위 클래스를 상속한 명령은 부모 핸들러로 가지 않는다. 의도라면 문제 없으나 docstring 에 명시가 없다. | 의도를 docstring 에 적는다. |
| 3 | Low | `bus.py:17-267` | 두 버스 구현이 거의 복제다(체인 구성·등록·조회). | 공통 기반 클래스로 합친다(사용 계획이 있을 때만). |
| 4 | Low | 파일 전체 | 저장소에서 쓰이지 않는다. `handlers/news_analysis.py:267-269` 의 `register_news_handlers` 는 이 버스에 bound method(`handler.handle`)를 넘기도록 짜여 있어, 연결하면 `execute` 의 `handler.handle(cmd)`(`bus.py:102`)가 `AttributeError` 를 낸다. | 미사용 골격으로 표시하거나 정리한다. |

## 테스트
`tests/` 에 이 모듈을 import 하는 테스트가 없다. 미들웨어 실행 순서, 중복 등록, 미등록 `KeyError` 시나리오가 비어 있다.

## 관련
- [`base.py`](base.py.md), [`middleware.py`](middleware.py.md)
- [`handlers/news_analysis.py`](handlers/news_analysis.py.md) (`register_news_handlers`)
