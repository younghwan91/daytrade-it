# `src/daytrade_it/infrastructure/external/news_poller.py`

> 기준 커밋 `a5f240c` · 221줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
`TossNewsClient` 와 `DartClient` 를 한 번에 폴링하고, 토스가 연속으로 실패하면 회로를 열어 DART 만 쓰도록 강등하는 조합기다(`news_poller.py:1-16`, `:48-62`). 저장은 하지 않고 기사 리스트만 돌려준다(`:9-15`). 런타임 호출자가 없다 — `src/`·`scripts/` 에서 `NewsPoller` 를 임포트하는 곳은 패키지 `__init__.py:7-10` 뿐이고, 장중 데몬은 `TossNewsClient` 를 직접 쓴다(`scripts/news_signal_poller.py:762`, `:816`). 테스트만 이 클래스를 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `CircuitState` | StrEnum | `CLOSED/OPEN/HALF_OPEN` | 토스 회로 상태(`:40-45`) |
| `NewsPoller` | 클래스 | `(toss_client=None, dart_client=None, failure_threshold=None, circuit_reset_seconds=None, poll_interval=None)` | 조합기(`:48-95`) |
| `NewsPoller.poll_once` | async 메서드 | `() -> list[NewsArticle]` | 토스 → DART 순서로 합친다(`:127-144`) |
| `NewsPoller.poll_forever` | async generator | `(max_iterations=None)` | `poll_interval` 간격 반복(`:211-221`) |
| `circuit_state`, `consecutive_toss_failures` | 프로퍼티 | | 상태 조회(`:108-116`) |

## 데이터 흐름
- **입력**: 런타임 호출자 없음(Grep: `src`/`scripts` 에서 `NewsPoller` 사용처 없음). 설정 `settings.krx_news.toss_failure_threshold`(기본 3), `circuit_reset_seconds`(기본 600초), `toss_poll_interval_seconds`(기본 180초) (`shared/config/settings.py:254-276`).
- **처리**: `poll_once` → `_poll_toss`(`:146-181`): OPEN 이고 리셋 시간이 안 지났으면 `[]`(`:147-150`), 지났으면 HALF_OPEN 으로 시험(`:151-152`) → `TossNewsClient.poll_once`. 예외면 실패 수 +1, HALF_OPEN 이거나 임계 도달이면 OPEN·시각 기록(`:156-174`). 성공이면 카운터·상태 초기화(`:175-181`). → `_poll_dart`(`:183-209`): 키가 없으면 건너뜀(`:195-197`), `DartQuotaExceededError`·`DartAPIError` 는 로그 후 `[]`.
- **출력/부작용**: 두 소스 기사를 이어 붙인 리스트. 경고·정보 로그. 저장 없음.
- **외부 의존**: `krx_news_client.DartQuotaExceededError`, `asyncio` 이벤트 루프 시계(`:124`, `:169`).

## 상태·동시성
- 가변 상태: `_consecutive_toss_failures`, `_circuit_state`, `_circuit_opened_at`(`:87-89`). 락 없음 — 한 태스크에서 순차 호출을 전제한다.
- 시각은 `asyncio.get_event_loop().time()`(단조 시계)이다(`:124`, `:169`).

## 에러 처리
- 토스: 모든 예외를 잡아 회로 카운트에 넣고 `[]`(`:156-174`). 재시도는 하위 라이브러리에 맡긴다(토스 15초 타임아웃·3회, `toss_news_client.py.md` 참고).
- DART: 키 없으면 호출 자체를 생략, 쿼터 초과·`DartAPIError` 는 삼킨다(`:198-209`). 그 밖의 예외(예: `DartClient.poll_once` 바깥에서 나는 매핑 오류)는 올라간다.
- 백오프는 회로 리셋 시간(기본 600초)뿐이다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:154-181` | 기본 `TossNewsClient` 는 토스 전체 장애에도 거의 항상 예외 없이 `[]` 를 돌려주므로(`toss_news_client.py:171`, 라이브러리 `strict=False`) 회로가 열리지 않고, 오히려 매번 "성공"으로 카운터가 리셋된다. 회로 차단기는 사실상 테스트의 가짜 클라이언트에서만 동작한다. 런타임 미사용이라 영향 없음. | 사용할 계획이면 `TossNewsClient` 가 `strict=True` 로 부르게 하거나 0건 연속을 실패로 센다. 쓸 계획이 없으면 제거 후보. |
| 2 | Low | `:124`, `:169` | 코루틴 안에서 `asyncio.get_event_loop()` 를 쓴다. 3.12 에서 동작하지만 `get_running_loop()` 가 의도를 정확히 나타낸다. | `asyncio.get_running_loop().time()` 또는 `time.monotonic()`. |
| 3 | Low | `:142` | 설정 `dart_poll_interval_seconds`(`shared/config/settings.py:260-265`)를 쓰지 않고 DART 를 토스 주기마다 부른다. | 쓰지 않는 설정을 지우거나 DART 주기를 따로 둔다. |
| 4 | Low | 모듈 전체 | 런타임 호출자가 없는 코드다(데몬은 `TossNewsClient` 직접 사용). | 데몬이 쓰지 않을 거면 README "What's real vs. still a stub" 에 미사용으로 적거나 제거한다. |

## 테스트
- `tests/unit/infrastructure/test_news_poller.py`: 병합(`:77-88`), 임계 미만 유지·임계 도달 개방·OPEN 시 DART 단독·HALF_OPEN 성공/실패(`:90-198`), DART 쿼터·`DartAPIError` 삼킴·키 없음 생략(`:200-239`), 토스 우선 순서(`:241`).
- 빈 시나리오: 실제 `TossNewsClient`(라이브러리 `strict=False`)와 결합했을 때 회로가 열리지 않는 점, `poll_forever`.

## 관련
- `./toss_news_client.py.md`, `./dart_client.py.md`
- `../../shared/config/settings.py`
