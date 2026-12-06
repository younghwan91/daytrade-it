# `src/daytrade_it/application/container.py`

> 기준 커밋 `a5f240c` · 177줄 · 계층: application · 실매매 경로: 아니오

## 역할
단순 DI 컨테이너다. 타입별로 구현 클래스·팩토리·수명(`SINGLETON`/`TRANSIENT`)을 등록하고 `resolve` 로 인스턴스를 만든다. gpt-quant-v2 유래(이력 `62fdab8` 하나). 이 타입을 참조하는 곳은 `interfaces/mcp/tools.py:28`(TYPE_CHECKING)·`tools.py:416` 의 `MCPToolContext.from_container` 하나인데, `from_container` 를 호출하는 코드가 저장소에 없다(Grep `from_container` 결과 정의만). 실행 경로에서 쓰이지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Lifetime` | Enum | `SINGLETON`, `TRANSIENT` | 수명 (`container.py:10-14`) |
| `Container.register` | 메서드 | `(service_type, implementation=None, factory=None, lifetime=TRANSIENT) -> Container` | 둘 다 없으면 자기 자신을 구현으로, 둘 다 있으면 `ValueError` (`container.py:45-79`) |
| `Container.register_instance` | 메서드 | `(service_type, instance) -> Container` | 기존 인스턴스를 싱글턴으로 등록 (`container.py:81-102`) |
| `Container.resolve` | 메서드 | `(service_type) -> T` | 미등록 시 `KeyError` (`container.py:104-133`) |
| `Container.is_registered` | 메서드 | `(service_type) -> bool` | (`container.py:148-157`) |
| `Container.clear` | 메서드 | `() -> None` | 등록·싱글턴 캐시 비움 (`container.py:159-162`) |
| `Container.create_scope` | 메서드 | `() -> Container` | 등록 dict 는 얕은 복사, 싱글턴 dict 는 **참조 공유** (`container.py:164-177`) |

## 데이터 흐름
- **입력**: 실호출자 없음. `MCPToolContext.from_container`(`interfaces/mcp/tools.py:416-441`)가 `resolve`·`is_registered` 를 쓰도록 짜여 있으나 그 함수가 호출되지 않는다.
- **처리**: `resolve` → 등록 조회(`container.py:116-120`) → 싱글턴 캐시 확인(`container.py:123-124`) → `_create_instance` 가 팩토리(`factory(self)`) 또는 `implementation()` 무인자 생성(`container.py:135-146`) → 싱글턴이면 캐시(`container.py:130-131`).
- **출력/부작용**: 인스턴스 반환, `_singletons` 캐시 갱신.
- **외부 의존**: 없음(표준 라이브러리).

## 상태·동시성
`_registrations`·`_singletons` 가변 dict. 락 없음. 싱글턴 생성은 확인-후-생성이라 스레드에서 동시에 `resolve` 하면 인스턴스가 두 번 만들어질 수 있다(async 단일 루프에서는 `_create_instance` 가 동기라 문제 없음). `create_scope` 는 부모와 `_singletons` 를 공유한다(`container.py:176`).

## 에러 처리
`register` 인자 충돌 `ValueError`(`container.py:70-71`), 미등록 `KeyError`(`container.py:116-117`), 구현·팩토리 모두 없음 `ValueError`(`container.py:146`). 팩토리 예외는 전파한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `container.py:173-176` | `create_scope` 가 `_singletons` 를 참조로 공유한다. 자식에서 `register(X, B, SINGLETON)` 로 덮어써도 부모가 이미 X 를 resolve 했다면 자식은 부모 인스턴스를 받는다(`container.py:123-124`). 반대로 자식이 먼저 resolve 하면 B 인스턴스가 공유 캐시에 들어가 부모의 `resolve(X)` 도 B 를 돌려준다. docstring 의 "부모에 영향 없이 덮어쓴다"(`container.py:167-168`)와 반대다. | 자식은 덮어쓴 타입의 싱글턴을 자기 캐시에 두고, 덮어쓰지 않은 타입만 부모로 위임한다. |
| 2 | Low | `container.py:73-77` | `register` 가 같은 타입을 다시 등록해도 `_singletons` 의 기존 인스턴스를 지우지 않는다. 이미 resolve 된 싱글턴은 재등록 뒤에도 옛 인스턴스가 반환된다. | 재등록 시 `self._singletons.pop(service_type, None)`. |
| 3 | Low | `container.py:144` | 구현을 인자 없이 `implementation()` 으로 만든다. 생성자 인자가 있는 서비스는 팩토리 없이 등록하면 resolve 시점에야 `TypeError` 가 난다. | 등록 시점에 시그니처를 검사하거나 docstring 에 명시한다. |
| 4 | Low | 파일 전체 | 호출 경로가 없는 미사용 코드다(`from_container` 미호출). | 정리 대상으로 표시한다. |

## 테스트
`tests/` 에 이 모듈을 import 하는 테스트가 없다. 스코프 격리, 재등록, 싱글턴 캐시 시나리오가 비어 있다.

## 관련
- `src/daytrade_it/interfaces/mcp/tools.py` (`MCPToolContext.from_container`)
- [`bus.py`](bus.py.md), [`base.py`](base.py.md)
