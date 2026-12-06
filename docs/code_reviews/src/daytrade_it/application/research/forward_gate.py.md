# `src/daytrade_it/application/research/forward_gate.py`

> 기준 커밋 `a5f240c` · 187줄 · 계층: application · 실매매 경로: 간접

## 역할
전진(forward) 승격 게이트의 순수 계산부다. 트레이더 장부 이벤트를 거래로 묶고(`ledger_trades`), 7개 조건(G1 평균 > 0, G2 날짜 클러스터 부트스트랩 CI 하한 > 0, G3 상위 1% 제외 평균 > 0, G4 음수일 ≤ 1/3, G5 Deflated Sharpe > 0.95, G6 무작위 대조 대비 p < 0.05, G7 ≥ 10일·30거래)을 판정한다(`:1-17`). CLAUDE.md 는 `promote=True` 와 사용자 승인 전에는 실매매 재개를 제안하지 않는다고 정하므로, 이 계산은 실매매 재개 여부를 가르는 간접 경로다. DB 없이 단위검증할 수 있게 입력은 순수 자료구조다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ROUND_TRIP_TOLL_BP` | 상수 | `36.7` | 왕복 비용 bp (`:31`) |
| `ExitPrice` | 타입 | `Callable[[str, datetime, float], float]` | 청산가 조회 콜백 |
| `Trade` | frozen dataclass | `(day, ticker, entry, exit, net_bp)` | |
| `ledger_trades` | 함수 | `(events, *, exit_price, toll_bp) -> list[Trade]` | 장부 → 거래 (`:45-78`) |
| `drop_days_without_market` | 함수 | `(trades, has_bars) -> (trades, dropped_days)` | 거래 종목 전부 분봉 없는 날 제거(휴장일 종이 체결) (`:81-91`) |
| `gate_report` | 함수 | `(trades, control_by_day, *, n_trials, seed=0, n_boot=2000, min_days=10, min_trades=30) -> dict` | 7개 게이트·promote (`:101-187`) |

## 데이터 흐름
- **입력**: `scripts/eval/forward_gate.py:35-40` import, `:135`(`ledger_trades`), `:138`(`drop_days_without_market`), `:142`(`gate_report`). 장부 행은 `AutoTrader._record` 형식(`ts` KST ISO). `exit_price` 는 스크립트의 `Bars.close_at_or_after`(tz-naive KST 비교).
- **처리**: `entry_submitted` 를 주문번호로 색인, `entry_resolved` 주문을 체결로 간주(`:52-53`), `fill` 행이 있으면 실제 평균가 우선(`:54-65`) → 각 `exit_submitted` 를 시간순으로 보며 그 종목 첫 청산과 짝(`:66-77`) → 청산가는 청산 fill(종목별 첫 값) 또는 `exit_price(ticker, ts_naive, limit)` → `net_bp = (exit/entry−1)×1e4 − toll`. `gate_report` 는 표준 라이브러리 통계, 부트스트랩·부호 뒤집기 순열검정(`random.Random(seed)`), `krx_quant_core.stats.sharpe.deflated_sharpe_from_sample`.
- **출력/부작용**: 거래 리스트, 보고서 dict(`promote` 포함). 부작용 없음.
- **외부 의존**: `krx_quant_core.stats.sharpe`.

## 상태·동시성
없음. 난수는 인자 `seed` 로 고정.

## 에러 처리
잡지 않는다. 표본이 부족하면 NaN 을 넣고 해당 게이트를 실패로 둔다(`:122-131`, `:135-136`, `:145-154`, `:157-172`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `forward_gate.py:31`; `scripts/eval/costs.py:24-27` | 비용을 36.7bp 리터럴로 고정한다. CLAUDE.md "비용은 리터럴로 쓰지 않는다. `scripts/eval/costs.py` 를 쓴다" 와 어긋나고, `costs.py` 가 내는 값(거래소 37.0~40.2bp, 코스닥 42.2~53.9bp)보다 낮아 코스닥·시초 진입 비중이 높을수록 게이트가 낙관적이다. 사전등록(`docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json`, "비용 36.7bp 그대로")이 고정한 값이라 규칙 위반이 아니라 등록된 한계다. | 보고서에 `costs.round_trip` 기준 G1~G6 를 보조 열로 함께 적어 차이를 드러낸다(판정 규칙은 그대로). |
| 2 | Low | `forward_gate.py:53`, `:62-65` | `entry_resolved` 를 체결로 간주한다. 트레이더는 주문이 사라졌을 때(키움: 체결·취소 구분 없음)와 상태 조회 예외에서도 `entry_resolved` 를 쓴다(`auto_trader.py:681-682`, `:883`). 청산 행이 있어야 거래가 되므로 미체결이 거래로 잡히지는 않지만, `entry_unknown` 이 실제 체결돼 청산된 경우는 반대로 빠진다. | `fill` 행 또는 청산 체결이 있는 경우를 우선하고, 짝 없는 `exit_submitted` 를 보고서에 센다. |
| 3 | Low | `forward_gate.py:56-60`, `:66-77` | 불타기(2주) 거래도 1주 수익률 하나로 센다. 불타기는 2026-09-23 부터 꺼져 있다(`auto_trader.py:146-148`). | 불타기 행이 있으면 경고를 남긴다. |
| 4 | Low | `forward_gate.py:156` | G6 는 대조가 있는 날만 쓰고 빠진 날 수를 보고하지 않는다. 대조 풀은 `data/news_judgments*` 에서 오는데, 런타임 호스트에는 실매매 시기(09-14~16) 판정 디렉터리 `data/news_judgments` 가 없다(`ls` 확인, 2026-12-06) — 그 날들은 G6 에서 조용히 빠진다. | 보고서에 G6 사용 일수를 넣는다. |

## 테스트
- `tests/unit/application/research/test_forward_gate.py`(7건): 진입·청산 짝과 비용 차감, 봉 없을 때 지정가 폴백, fill 우선, 한쪽만 fill, 깨끗한 우위 통과·이상치 실패, 얇은 표본 거부, 휴장일 제거.
- 비어 있는 시나리오: `entry_resolved` 이지만 미체결(청산 없음), `entry_unknown` 후 청산, 불타기 2주.

## 관련
- [`scripts/eval/forward_gate.py`](../../../../../../scripts/eval/forward_gate.py)
- [`src/daytrade_it/application/trading/auto_trader.py`](../../../../../../src/daytrade_it/application/trading/auto_trader.py)
- [`scripts/eval/costs.py`](../../../../../../scripts/eval/costs.py)
- [`docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json`](../../../../../../docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json)
