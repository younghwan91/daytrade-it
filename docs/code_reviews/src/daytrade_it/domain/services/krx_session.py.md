# `src/daytrade_it/domain/services/krx_session.py`

> 기준 커밋 `a5f240c` · 38줄 · 계층: domain · 실매매 경로: 예

## 역할
KRX 정규장 경계(`REGULAR_OPEN` 09:00 은 core 재수출, `REGULAR_END` 15:33)와 애프터마켓 오염 시작일, 분봉에서 직전 정규장 종가를 뽑는 함수를 둔 정본이다
(`krx_session.py:1-38`). 2026-09-14 부터 일봉 종가가 애프터마켓 체결로 오염돼(CLAUDE.md "데이터 함정"), 라이브 추격 금지(R17)는 분봉 `REGULAR_OPEN <= ts < REGULAR_END`
마지막 봉 종가를 쓴다. 라이브 경로: `infrastructure/external/quant_airflow_db_client.py:40,505-524`(`get_regular_session_close`) → `application/signals/entry_filter.py:124-127`.
연구 경로: `scripts/eval/krx_session.py:36,67`, `scripts/eval/replay_parity.py:79,280,302`.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `REGULAR_OPEN` | 재수출 상수 | `time(9,0)` | `krx_quant_core.market.session`(`:17`) |
| `REGULAR_END` | 상수 | `time(15,33)` | 정규장 + 종가 단일가 봉의 배타 상한(`:23-25`) |
| `AFTERMARKET_FROM` | 상수 | `date(2026,9,14)` | 일봉 오염 첫 거래일(`:22`) |
| `last_regular_closes` | 함수 | `[P](rows: Iterable[(code, ts, close)], day) -> dict[code, (close, date)]` | `day` 이전 마지막 정규장 봉(`:28-38`) |

## 데이터 흐름
- **입력**: `(code, ts, close)` 분봉 행. `ts` 는 naive KST(`:31` docstring, `minute_bars.ts` 규약).
- **처리**: `ts.date() >= day` 이거나 `ts.time()` 이 `[REGULAR_OPEN, REGULAR_END)` 밖이면 건너뜀(`:34`) → 종목별 최대 `ts` 유지(`:36-37`) → `(close, date)` 반환(`:38`).
- **출력/부작용**: dict 반환. 부작용 없음.
- **외부 의존**: `krx-quant-core==0.7.0`.

## 상태·동시성
없음(순수 함수).

## 에러 처리
없음. aware `ts` 가 섞이면 `.time()` 이 해당 시간대의 시각을 돌려 조용히 잘못 걸러진다(호출 규약상 naive KST).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:25`, `:34`, 라이브 `quant_airflow_db_client.py:505-524` | 장 마감이 늦춰지는 날(대학수학능력시험일: 10:00~16:30)을 모른다. 그날 정규장 마지막 봉은 16:30 인데 `< 15:33` 상한 때문에 15:32 봉이 "정규장 종가"가 되어, 다음 날 라이브 R17 의 기준가가 틀린다. 연구 코드는 이미 이 예외를 알고 있다 — `scripts/eval/autoresearch/prepare.py:130-131` `LATE_CLOSE = {date(2025,11,13): time(16,33)}`. 정본(이 파일)과 라이브 쿼리에는 없다. 2026년 수능일(2026-11-19 로 알려짐, 미확인) 다음 거래일 판정이 영향받았을 수 있다. 현재 `--paper` 라 실주문 영향은 없다. | `LATE_CLOSE` 를 이 모듈로 옮겨 날짜별 상한(`regular_end_for(day)`)을 제공하고, `get_regular_session_close` SQL·`last_regular_closes`·연구 코드가 모두 이를 쓰게 한다. 회귀 테스트를 추가한다. |
| 2 | Low | `:17`, core `REGULAR_CLOSE=15:30` | core 에는 `REGULAR_CLOSE = time(15,30)`(core `market/session.py:38`)이 따로 있고 이 파일은 `REGULAR_END = 15:33` 을 쓴다. 의미(마감 시각 vs 마지막 봉 배타 상한)가 다르지만 이름이 비슷해 혼용 위험이 있다. | docstring 에 "`REGULAR_CLOSE` 를 쓰지 말 것"을 명시한다. |

## 테스트
`tests/unit/scripts/test_krx_session.py:71-80`(`last_regular_closes` 가 애프터마켓 봉과 당일을 건너뜀). 라이브 쿼리 쪽은 `tests/unit/application/signals/test_entry_filter.py`, `tests/unit/application/replay/test_prev_close.py`, `tests/integration/test_quant_airflow_db_client_integration.py`.
비어 있는 시나리오: 장 마감 연장일(수능일), VI 연장 15:32 봉, 개장 지연일(새해 첫 거래일 10:00 개장).

## 관련
- [../../../../../../scripts/eval/krx_session.py](../../../../../../scripts/eval/krx_session.py), [../../../../../../scripts/eval/autoresearch/prepare.py](../../../../../../scripts/eval/autoresearch/prepare.py)
- [../../../../../../src/daytrade_it/application/signals/entry_filter.py](../../../../../../src/daytrade_it/application/signals/entry_filter.py)
- [../../../../../../src/daytrade_it/application/replay/prev_close.py](../../../../../../src/daytrade_it/application/replay/prev_close.py)
- [../../../../../../docs/research/README.md](../../../../../../docs/research/README.md)
