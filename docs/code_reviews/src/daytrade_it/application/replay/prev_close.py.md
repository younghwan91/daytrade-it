# `src/daytrade_it/application/replay/prev_close.py`

> 기준 커밋 `a5f240c` · 244줄 · 계층: application · 실매매 경로: 아니오

## 역할
리플레이 날짜별 전일 종가를 한 번 동결해 `data/eval/prev_close/YYYY-MM-DD.json` 에 두고, 그날 라이브 추격 금지 필터(R17)가 읽었던 입력을 그대로 돌려주는 대역 DB(`FrozenPrevCloseDB`)를 제공한다(`:1-23`). `daily_bars_adjusted` 는 사후 수정되므로 동결이 필요하다. 2026-10-13(`REGULAR_CLOSE_FROM`) 이전 날은 일봉(애프터마켓 포함) 기준, 이후는 정규장 종가 + 동결된 일봉 행을 내주고 판정은 `entry_filter.choose_prev_close` 하나가 한다. `krx`(정규장 종가)는 `SimBroker` 가격제한 기준가(R18)이기도 하다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SOURCE` | 상수 | `str` | 동결 파일에 남기는 출처 설명 |
| `FrozenPrevCloses` | frozen dataclass | `(day, closes, krx={}, flags=[], missing=[], daily=None)` | 동결본 (`:52-146`) |
| `.prices` / `.krx_prices` | 프로퍼티 | `dict[str, Decimal]` | 애프터마켓 포함 종가 / 정규장 종가 |
| `.regular_no_chase` | 프로퍼티 | `bool` | `day >= REGULAR_CLOSE_FROM` |
| `.daily_input` | 메서드 | `(code, *, start, end) -> (Decimal, date)\|None` | 라이브 필터의 일봉 입력 (`:85-99`) |
| `.regular_input` | 메서드 | `(code, *, before, lookback_days) -> ...\|None` | 정규장 입력, 전환 전엔 None (`:101-110`) |
| `.no_chase_basis` / `.no_chase_prices` / `.no_chase_fallbacks` | 프로퍼티 | | 종목별 R17 기준 (`:112-142`) |
| `.prev_session` | 프로퍼티 | `date` | `closes` 날짜 최댓값 (`:144-146`) |
| `dump_prev_closes` / `load_prev_closes` | 함수 | | JSON 왕복 (`:149-194`) |
| `FrozenPrevCloseDB` | 클래스 | `get_adjusted_daily_bars(ticker, *, start, end)`, `get_regular_session_close(ticker, *, before, lookback_days)` | `QuantAirflowDBClient` 대역 (`:197-230`) |

## 데이터 흐름
- **입력**: `scripts/eval/replay_parity.py:66-71` 이 import, `frozen_prev_closes`(`:353-404`)가 만들고 `prepare_day`(`:1112-1141`)·`main`(`:1182-1187`)이 쓴다. `FrozenPrevCloseDB` 는 `replay_day` 의 `db_client` 로 들어가 `entry_filter.generate_no_chase_confirmation` 이 호출한다(`entry_filter.py:118`, `:126`). 가격 `Decimal`, 날짜 `date`.
- **처리**: `daily_input` 은 전환 후이고 `daily` 가 있으면 `daily`, 아니면 `closes` 에서 찾아 기간 밖이면 None(`:93-99`). `regular_input` 은 전환 전이면 None, 아니면 `krx` 에서 `[before-lookback, before)` 범위만(`:105-110`). `no_chase_basis` 는 같은 두 입력을 `choose_prev_close` 에 넣는다(`:119-130`).
- **출력/부작용**: 파일 쓰기(`dump_prev_closes`, 디렉터리 생성), 그 밖엔 순수.
- **외부 의존**: `entry_filter`(`choose_prev_close`, `LOOKBACK_DAYS`, `REGULAR_CLOSE_FROM`, `DAILY_FALLBACK`), `AdjustedDailyBar`, `RegularSessionClose`.

## 상태·동시성
불변 dataclass. 없음.

## 에러 처리
잡지 않는다. 파일 형식 오류는 `KeyError`/`ValueError` 로 올라간다. `prev_session` 은 `closes` 가 비면 `ValueError`(`:146`, `max()` 빈 시퀀스).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `prev_close.py:144-146`; `scripts/eval/replay_parity.py:1125`, `:1140` | `prev_session` 은 `closes` 가 비면 `ValueError` 를 낸다. `prepare_day` 가 커버리지 검사(`check_prev_close_coverage`, `:1132`)보다 먼저 이 값을 출력하므로, 모든 종목이 결측인 날은 `ReplayDataError` 가 아닌 일반 예외로 전체 실행이 죽는다(`main` 은 `ReplayDataError` 만 잡는다, `:1194`). | 비면 `ReplayDataError` 를 내거나 커버리지 검사를 먼저 한다. |
| 2 | Low | `prev_close.py:236`, `:240` | 대역이 `Decimal` 을 `float` 로 바꿔 `AdjustedDailyBar`/`RegularSessionClose` 를 만들고, 필터는 다시 `Decimal(str(float))` 로 읽는다(`entry_filter.py:98`, `:100`). 정수 원 단위 가격이라 현재는 손실이 없다. | 해당 없음(기록용). |

## 테스트
- `tests/unit/application/replay/test_prev_close.py`(10건): JSON 왕복, 대역 반환, 필터 연동, `prev_session`, 정규장 vs 통합 종가, 전환 전후 입력, 폴백, 오래된 정규장 봉, `daily` 왕복.
- 간접: `tests/unit/scripts/test_replay_parity.py`(동결·재사용·거부, 라이브와 같은 선택).
- 비어 있는 시나리오: 모든 종목이 결측인 동결본(#1).

## 관련
- [`src/daytrade_it/application/signals/entry_filter.py`](../../../../../../src/daytrade_it/application/signals/entry_filter.py)
- [`scripts/eval/replay_parity.py`](../../../../../../scripts/eval/replay_parity.py)
- [`src/daytrade_it/domain/services/krx_session.py`](../../../../../../src/daytrade_it/domain/services/krx_session.py)
