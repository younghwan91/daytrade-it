# `scripts/eval/forward_gate.py`

> 기준 커밋 `a5f240c` · 206줄 · 계층: scripts · 실매매 경로: 간접

## 역할
전진 승격 게이트를 장부에 돌리는 CLI 다. 매 거래일 15:50 크론(`deploy/crontab.simnode:23`)이 돌려 `data/eval/forward_gate/latest.{json,md}`·`<오늘>.md` 와, 정규장 종가 기준 구간(`REGULAR_CLOSE_FROM`=2026-10-13~) 보고서 `data/eval/forward_gate/regular_close/` 를 쓴다(`:13-17`). 계산은 `application/research/forward_gate.py` 가 하고, 이 파일은 장부·판정 아카이브·kr_quant 분봉을 읽어 넘긴다. `promote: true` 가 아니면 실매매 재개 논의를 하지 않는다는 규칙(CLAUDE.md "실매매 안전")의 입력이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| CLI | 진입점 | `--since DATE(기본 2026-09-14) --n-trials 200 --seed 0 --no-regular-segment` | `main` (`:178-202`) |
| `Bars` | 클래스 | `(cursor)`; `day(code, day)`, `close_at_or_after(code, ts, fallback)`, `open_after(code, ts)`, `close_by(code, day, t=15:00)` | 분봉 캐시 (`:64-97`) |
| `random_control` | 함수 | `(bars, days, rng, draws=300) -> dict[date, float]` | 무작위 5종목 대조 (`:100-124`) |
| `gate_since` | 함수 | `(bars, since, *, n_trials, seed) -> dict` | 장부 → 게이트 보고서 (`:127-148`) |
| `write_report` | 함수 | `(rep, out, label="") -> str` | md·json 쓰기 (`:151-175`) |
| `ROOT`, `OUT`, `REGULAR_OUT` | 상수 | 레포 루트 기준 경로 | `:44-47` |

## 데이터 흐름
- **입력**: 크론. 환경 변수 `KR_QUANT_DB`, 없으면 `../quant-airflow/.env` 를 직접 파싱(`:50-61`). 파일 `data/auto_trader*/YYYY-MM-DD.jsonl`(`:131`), `data/news_judgments*/YYYY-MM-DD.jsonl`(`:103`). kr_quant `minute_bars`(tz-naive KST). 장부 `ts`·판정 `judged_at` 은 KST aware 문자열을 `.replace(tzinfo=None)` 으로 KST 벽시계로 만든다(`application/research/forward_gate.py:71`, `:113`).
- **처리**: 장부 파일별로 `ledger_trades`(청산가 = 청산 제출 시각 이후 첫 봉 종가, `:79-83`) → 휴장일 제거(`:138`) → 대조: 판정 점수 > `SIGNAL_THRESHOLD`, 14:30 이전 판정, 판정 직후 봉 시가 진입 → 15:00 봉 종가 청산, 비용 차감, 하루 5종목 무작위 300회 평균(`:100-124`) → `gate_report` → 보고서(`:142-148`). 정규장 구간은 `max(since, REGULAR_CLOSE_FROM)` 로 한 번 더(`:196-201`).
- **출력/부작용**: `data/eval/forward_gate/{latest.json,latest.md,<YYYY-MM-DD>.md}`, `regular_close/` 같은 세트. 표준출력에 md. DB 읽기만.
- **외부 의존**: `psycopg2`, `application.research.forward_gate`, `entry_filter.REGULAR_CLOSE_FROM`, `anthropic_client.SIGNAL_THRESHOLD`.

## 상태·동시성
`Bars.cache` 는 실행 동안만. 연결은 닫지 않고 프로세스 종료에 맡긴다(`:192`). 같은 15:50 에 하나만 돈다.

## 에러 처리
잡지 않는다. DB 연결 실패·파일 형식 오류는 그대로 죽고 `cron.log` 에 남는다. `KR_QUANT_DB` 가 끝내 없으면 `sys.exit` 메시지(`:57-58`). `.env` 파일이 없으면 `FileNotFoundError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `forward_gate.py:131`, `:103` | `data/auto_trader*` 와 `data/news_judgments*` 를 glob 으로 합친다. 실매매·종이 장부가 같은 날짜에 둘 다 있으면 그날 거래가 두 번 들어가고(파일별 처리라 중복 제거 없음), 이름이 `auto_trader` 로 시작하는 다른 디렉터리(예: 백업·실험)도 섞인다. 현재 런타임 호스트에서는 날짜가 겹치지 않는다(`auto_trader` 09-14~16, `auto_trader_paper` 09-17~, 2026-12-06 `ls` 확인). 실매매 재개 첫날 종이 데몬을 함께 돌리면 바로 겹친다. | 디렉터리를 명시 목록으로 두고, 같은 날짜가 두 디렉터리에 있으면 실패하거나 어느 쪽을 쓰는지 보고서에 적는다. |
| 2 | Low | `forward_gate.py:79-83` | 청산가 = 청산 **제출** 시각 이후 첫 봉의 종가다. 재가격으로 실제 매도가 몇 분 뒤 할인가에 체결됐어도 첫 제출 기준이다(종이 장부는 `fill` 행이 있어 이 경로를 덜 탄다). 제출 시각 이후 정규장 봉이 없으면 16:00 이후 애프터마켓 봉 종가가 잡힐 수 있다(분봉에 16:00~19:59 봉이 섞인다, CLAUDE.md "데이터 함정"). | 검색을 `ts < 15:33` 로 막는다(`domain/services/krx_session.REGULAR_END`). |
| 3 | Low | `forward_gate.py:174`, `:145` | 파일명·`generated_at` 이 호스트 로컬 시간(`dt.date.today()`, `dt.datetime.now()`)이다. KST 호스트 전제(미확인). | KST 명시. |
| 4 | Low | `forward_gate.py:100-124` | 대조는 추격 금지 필터·진입 마감·한도를 적용하지 않은 매수 풀에서 뽑는다. 정책과 대조의 차이에 필터 효과가 섞인다. 사전등록 정의라면 의도된 것이다(미확인). | 보고서에 대조 정의를 명시한다. |

## 테스트
이 스크립트를 import 하는 테스트는 없다(`tests/` 의 `forward_gate` 는 `application.research.forward_gate` 만 다룬다, `tests/unit/application/research/test_forward_gate.py`). 비어 있는 시나리오: 두 장부 디렉터리의 같은 날짜(#1), 제출 이후 정규장 봉 없음(#2), `random_control` 의 풀·시각 경계.

## 관련
- [`src/daytrade_it/application/research/forward_gate.py`](../../../../src/daytrade_it/application/research/forward_gate.py)
- [`deploy/crontab.simnode`](../../../../deploy/crontab.simnode)
- [`docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json`](../../../../docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json)
