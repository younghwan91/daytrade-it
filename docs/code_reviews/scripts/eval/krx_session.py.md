# `scripts/eval/krx_session.py`

> 기준 커밋 `a5f240c` · 113줄 · 계층: scripts · 실매매 경로: 아니오

## 역할
연구 스크립트가 일봉을 읽는 정문이다. 2026-09-14 부터 KRX 애프터마켓(16:00~20:00) 체결이 키움 일봉·`daily_bars` 의 고가·저가·종가·거래대금에 섞였으므로, 그 이후 행의 해당 열을 `minute_bars` 정규장(09:00 <= ts < 15:33) 집계로 바꿔 준다(`:1-25`). 시가는 오염되지 않아 그대로 둔다. `last_regular_closes` 는 운영 정본 `domain/services/krx_session.py` 를 재수출한다. `tests/unit/scripts/test_research_price_gate.py` 가 이 모듈을 거치지 않고 `daily_bars` 를 읽으며 가격제한을 계산하는 스크립트를 막는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `AFTERMARKET_FROM`, `REGULAR_OPEN`, `REGULAR_END`, `last_regular_closes` | 재수출 | | `domain/services/krx_session.py` |
| `PATCHED` | 상수 | `("high","low","close","trade_value")` | 바꾸는 열 (`:53`) |
| `regular_session_bars` | 함수 | `(con, first, last) -> DataFrame[code,date,high,low,close,trade_value(백만원)]` | 분봉 정규장 집계 (`:56-72`) |
| `patch_regular` | 함수 | `(daily, session) -> DataFrame` | 오염 행 열 교체, `regular` 열 추가 (`:75-95`) |
| `regular_daily` | 함수 | `(con, first, last) -> DataFrame` | `daily_bars` + 패치 (`:98-113`) |

## 데이터 흐름
- **입력**: `scripts/eval/rr_entry_filter.py:40`, `scripts/eval/volume_entry.py:31`(`regular_daily`), `scripts/eval/news_drift_20d.py:30`(`AFTERMARKET_FROM`), `scripts/eval/autoresearch/prepare.py:429`(경계 상수). DB 연결 객체(psycopg2). `minute_bars.ts` 는 시간대 없는 KST, `daily_bars.trade_value` 는 백만원.
- **처리**: `regular_daily` → `daily_bars` 기간 SELECT(`:103-108`) → 마지막 날이 9-14 이전이면 빈 세션으로 패치(전부 `regular=True`) → 아니면 `regular_session_bars(max(first, 9-14), last)` 로 집계(`ts::time` 범위, `array_agg(close ORDER BY ts DESC)[1]`, `sum(trade_value)/1e6`) → `patch_regular`: 9-14 이후 행을 (code, date) 로 reindex 해 열 교체, 세션 행이 없으면 NaN, `regular` = 종가 유한 여부(`:84-95`).
- **출력/부작용**: DataFrame. DB 읽기만.
- **외부 의존**: `pandas`, `numpy`, `daytrade_it.domain.services.krx_session`.

## 상태·동시성
없음.

## 에러 처리
잡지 않는다. 쿼리·형 변환 오류는 그대로 올라간다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `krx_session.py:63` | 분봉 거래대금을 `/1e6` 해 백만원으로 맞추는데, 이는 `minute_bars.trade_value` 가 원 단위라는 전제다. 코드·문서 어디에도 분봉 단위가 적혀 있지 않다(미확인). 단위가 다르면 9-14 이후 거래대금 문턱이 1e6 배 어긋난다(같은 종류 사고: f09f4c8, CLAUDE.md "데이터 함정"). 문서의 검산(`:13-14`, 거래대금 비 중앙값 0.999)이 맞다면 원 단위가 옳다. | 단위 주석을 `minute_bars` 필드 설명(`quant_airflow_db_client.py`)과 함께 남기고, 테스트에 단위 검산을 넣는다. |
| 2 | Low | `krx_session.py:68`, `:103-108` | `pd.read_sql` 에 psycopg2 연결을 직접 넘긴다. pandas 2.x 는 SQLAlchemy 가 아닌 DBAPI 연결에 `UserWarning` 을 낸다. 동작에는 영향이 없다. | 해당 없음(기록용). |

## 테스트
- `tests/unit/scripts/test_krx_session.py`(5건): 9-14 이후 행 교체·시가 유지, 이전 행 불변, 분봉 없을 때 NaN, 상한가 기준가 = 정규장 종가, `last_regular_closes` 의 애프터마켓·당일 제외.
- `tests/unit/scripts/test_research_price_gate.py`: 연구 스크립트의 직접 `daily_bars` SELECT 차단.
- 비어 있는 시나리오: `regular_session_bars` 의 SQL 자체(DB 없이 패치 함수만 검증), 거래대금 단위.

## 관련
- [`src/daytrade_it/domain/services/krx_session.py`](../../../../src/daytrade_it/domain/services/krx_session.py)
- [`scripts/eval/replay_parity.py`](../../../../scripts/eval/replay_parity.py)
- [`tests/unit/scripts/test_research_price_gate.py`](../../../../tests/unit/scripts/test_research_price_gate.py)
