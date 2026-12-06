# `src/daytrade_it/infrastructure/external/quant_airflow_db_client.py`

> 기준 커밋 `a5f240c` · 793줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
quant-airflow 가 적재하는 TimescaleDB(`kr_quant`)를 psycopg2 로 읽기 전용으로 조회하는 클라이언트다(`quant_airflow_db_client.py:1-29`). 일봉(수정주가), 정규장 마지막 분봉 종가, 종목 마스터, 수급, 업종지수, 실적, 컨센서스, 뉴스 판정을 Pydantic DTO 로 돌려준다(`:98-250`). 장중 데몬의 종목 마스터·추격 금지(R17) 전일 정규장 종가 조회(`src/daytrade_it/application/signals/entry_filter.py:118-130`, `scripts/news_signal_poller.py:644`, `:689-690`)와 리플레이·백테스트·연구 스크립트가 모두 이 클라이언트를 쓴다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `judged_at_to_kst` | 함수 | `(dt.datetime) -> dt.datetime` | UTC 저장 `judged_at` → KST, naive 는 UTC 로 간주(`:61-81`) |
| `AdjustedDailyBar` | DTO | code, date, OHLC, volume, trade_value(백만원), source | `daily_bars_adjusted` 행(`:98-116`). docstring 에 애프터마켓 혼입 경고 |
| `RegularSessionClose` | DTO | code, date, close | 정규장 마지막 분봉(`:119-128`) |
| `StockInfo` | DTO | code, name, market, sector | `stocks` 행(`:131-137`) |
| `SupplyDemandRow` | DTO | close, flu_rt(%×100), 투자자별 순매수 수량 | `supply_demand`(`:140-161`) |
| `SectorIndexRow` | DTO | OHLC ×100 정수 | `sector_index`(`:164-179`) |
| `EarningsRow` | DTO | avail_date, known_date, knowledge_date … | `earnings`(`:182-211`) |
| `ConsensusRow` | DTO | target_mean 등 | `consensus`(`:214-224`) |
| `NewsJudgmentRow` | DTO | `from_raw(*, judged_at, **fields)` | `news_judgments`, KST 파생(`:227-250`) |
| `QuantAirflowDBClient` | 클래스 | `(*, host, port, dbname, user, password, connect_timeout, statement_timeout_s, settings)` | 아래 메서드(`:258-780`) |
| `.connect/.close/.ping` | 메서드 | | 읽기 전용 연결(`:339-425`) |
| `.get_adjusted_daily_bars` | 메서드 | `(ticker, *, start=None, end=None) -> list[AdjustedDailyBar]` | 날짜 오름차순(`:446-491`) |
| `.get_regular_session_close` | 메서드 | `(ticker, *, before: date, lookback_days: int) -> RegularSessionClose \| None` | `before` 미만 최신 정규장 분봉(`:497-524`) |
| `.get_stock_master` | 메서드 | `() -> dict[str, StockInfo]` | `:530-533` |
| `.get_latest_supply_demand` / `.get_latest_sector_index` | 메서드 | `-> Row \| None` | `:539-592` |
| `.get_earnings` | 메서드 | `(ticker, *, asof=None, known_before=None) -> list[EarningsRow]` | 버전·가용일 필터(`:598-682`) |
| `.get_consensus` / `.get_latest_consensus` | 메서드 | | `:688-712` |
| `.get_news_judgments` | 메서드 | `(ticker, *, judged_after_kst, judged_before_kst, limit=200)` | KST 경계 → UTC 변환(`:718-780`) |

## 데이터 흐름
- **입력**: 데몬 `scripts/news_signal_poller.py:680`(`QuantAirflowDBClient(statement_timeout_s=30)`, `:621`), `:644`(시작 시 005930 정규장 종가 점검), `:689-690`(종목 마스터·일봉); `src/daytrade_it/application/signals/entry_filter.py:45,118-130`(R17 전일 종가); `src/daytrade_it/application/signals/news_entry.py:21`; 리플레이 `src/daytrade_it/application/replay/prev_close.py:41`, `day_replay.py:42`, `events.py:24`; `src/daytrade_it/application/handlers/backtest.py:47,196`; `src/daytrade_it/interfaces/mcp/tools.py:1261`; `scripts/eval/build_replay_events.py:48,130,248`, `scripts/eval/replay_parity.py:83,1159`, `scripts/research/backtest_smoke.py:99`. 인자: `Ticker`(6자리), `dt.date` 또는 `YYYY-MM-DD` 문자열, KST datetime.
- **처리**: `_connection_kwargs`(`:328-337`: 명시 인자 → 설정 폴백) → `connect`(`:339-396`: `psycopg2.connect`, `set_session(readonly=True, autocommit=True)` `:376`, 선택적 `SET statement_timeout` `:377-387`) → `_query`(`:427-440`: 커서 실행·`fetchall`) → 행 튜플을 DTO 로 위치 매핑.
  - 정규장 종가: `minute_bars` 에서 `ts >= before - lookback`, `ts < before`, `ts::time` 이 `[REGULAR_OPEN, REGULAR_END)`(= 09:00, 15:33, `domain/services/krx_session.py:17,25`) 인 최신 1행(`:507-524`). `ts` 는 시간대 없는 KST 라 변환하지 않는다(`:502-503`) — CLAUDE.md 데이터 함정과 일치.
  - 실적: `DISTINCT ON (code, period)` 최신 `knowledge_date`, `asof` 가 있으면 그 이하(`:647-659`). `known_date = GREATEST(avail_date, 최초 정기보고서 접수일)` — Postgres `GREATEST` 는 NULL 을 무시하므로 접수일이 없으면 `avail_date`(`:644-645`). `known_before` 는 SQL 이 아니라 파이썬에서 거른다(`:678-681`).
  - 뉴스 판정: KST 경계를 `_kst_to_utc`(`:777-780`)로 UTC 변환해 비교, 행마다 `judged_at_kst` 파생(`:761-775`).
- **출력/부작용**: DTO 리스트/딕셔너리/None. 연결 성공·실패 info/error 로그(호스트·포트·DB명만, 비밀번호 없음 `:355-361`, `:389-394`). DB 쓰기 없음(세션 읽기 전용 + 모듈에 DML 없음, 테스트 `test_quant_airflow_db_client.py:314-330`).
- **외부 의존**: `psycopg2-binary>=2.9.9`(`pyproject.toml:33`), `krx_quant_core.market.session.KST`, `domain.services.krx_session.REGULAR_OPEN/REGULAR_END`, 설정 `QuantAirflowDBSettings`(env 접두 `GPTQ_QUANT_AIRFLOW_DB_`, `connect_timeout` 기본 5초 범위 1~60, `shared/config/settings.py:285-340`).

## 상태·동시성
- 연결 1개를 지연 생성해 재사용한다(`:318`, `:348-349`). 커넥션 풀 없음.
- 모든 메서드가 동기(블로킹) psycopg2 호출이다. 비동기 데몬은 이를 이벤트 루프 위에서 직접 부르므로 쿼리 시간만큼 루프가 멈춘다(데몬은 `statement_timeout` 30초로 상한을 둔다, `scripts/news_signal_poller.py:621,680`; 첫 냉 읽기 ~15초 기록 `:642`).
- `_settings` 는 첫 사용 때 `get_settings()` 에서 지연 로드해 캐시한다(`:320-326`).
- 스레드 간 공유 시 psycopg2 커넥션은 스레드 안전하지만 커서는 공유하지 않는다 — 이 클래스는 호출마다 커서를 새로 연다(`:430`).

## 에러 처리
- 연결 실패: `psycopg2.Error` → `DatabaseError(DATABASE_CONNECTION_ERROR)`(`:352-371`). `connect_timeout` 은 정수 초로 libpq 에 전달(`:336`).
- `statement_timeout` 설정 실패: 연결을 닫고 `DatabaseError`(`:377-387`).
- 쿼리 실패(타임아웃 포함): `DatabaseError(DATABASE_QUERY_ERROR, query=sql)`(`:433-440`). 재시도·백오프 없음. 연결이 끊긴 경우 psycopg2 가 `conn.closed` 를 0 이 아닌 값으로 바꾸므로 **다음** 호출에서 재연결된다(`:348`) — 실패한 그 쿼리는 재시도되지 않는다.
- autocommit 이므로 실패 후 트랜잭션 중단 상태가 남지 않는다(`:376`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:336` | `int(connect_timeout)` 이 1초 미만 명시값을 0 으로 자른다. libpq 에서 `connect_timeout=0` 은 무한 대기다. 설정 경로는 `ge=1.0` 이라 안전하고 명시 인자에서만 생긴다. | `max(1, math.ceil(...))` 로 올림한다. |
| 2 | Low | `:331-336` | `or` 폴백이라 명시한 `port=0`·빈 문자열 비밀번호 등이 조용히 설정값으로 바뀐다. | `is not None` 비교로 바꾼다. |
| 3 | Low | `:783-793` | `__all__` 에 `StockInfo`, `RegularSessionClose` 가 없다. 둘 다 외부에서 직접 임포트된다(`scripts/news_signal_poller.py:91`, `src/daytrade_it/application/replay/day_replay.py:42`, `events.py:24`). 명시 임포트는 동작하므로 실해는 없다. | `__all__` 에 추가한다. |
| 4 | Low | `:507-519` | 정규장 경계가 09:00~15:33 고정이다(`domain/services/krx_session.py:25`). 수능일처럼 KRX 가 개장·폐장을 늦추는 날에는 정규장 마지막 체결 일부가 경계 밖으로 빠질 수 있다(2026 년 특례 시간표는 미확인). 경계 정의는 `domain/services/krx_session.py` 소관이다. | 특례일 달력을 krx-quant-core 세션 모듈에 두고 경계를 날짜별로 받는다. 최소한 특례일 목록을 테스트로 고정한다. |
| 5 | Low | 클래스 전체 | 동기 psycopg2 를 비동기 데몬 루프에서 직접 부른다(`scripts/news_signal_poller.py:644,689`, `entry_filter.py:118-130`). 쿼리당 최대 30초 루프가 멈춘다. | 데몬 쪽에서 `asyncio.to_thread` 로 감싸거나, 진입 필터용 전일 종가를 장 시작 전에 일괄 조회해 캐시한다. |

## 테스트
- 단위 `tests/unit/infrastructure/test_quant_airflow_db_client.py`: KST 변환(`:40-80`), 일봉 매핑·빈 결과·경계 생략(`:109-165`), 수급(`:170-180`), 실적 `known_date`·`known_before`(`:191-220`), 뉴스 판정(`:223-275`), 읽기 전용 세션·`statement_timeout` 옵트인(`:277-312`), DML 부재·raw execute 부재(`:314-330`).
- 통합 `tests/integration/test_quant_airflow_db_client_integration.py`(실 DB 필요): 쓰기 거부(`:117`), 정규장 종가가 애프터마켓 종가가 아님(`:158`), 분봉 없는 종목 None(`:168`).
- 빈 시나리오: 연결 끊김 후 재연결, `connect_timeout` 소수 입력, `get_consensus`·`get_latest_sector_index` 단위 테스트(미확인), `asof` 와 `known_before` 동시 사용.

## 관련
- `../../domain/services/krx_session.py`, `../../application/signals/entry_filter.py`, `../../application/replay/prev_close.py`
- `../../../../../scripts/news_signal_poller.py`
- `../../../../../CLAUDE.md` "데이터 함정" 절
