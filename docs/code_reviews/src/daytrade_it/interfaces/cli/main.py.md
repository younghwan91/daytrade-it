# `src/daytrade_it/interfaces/cli/main.py`

> 기준 커밋 `a5f240c` · 128줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`gptq` 콘솔 스크립트(`pyproject.toml:75` → `daytrade_it.interfaces.cli.main:app`)의 Typer 앱이다. gpt-quant-v2 에서 온 스켈레톤으로 7개 명령 전부가 문자열만 출력하는 자리표시자다(`main.py:32`, `50`, `73`, `89`, `100`, `111-114`). 실제로 동작하는 로직은 `backtest` 의 simnode 가드(`require_backtest_host`, `main.py:64-68`)뿐이다. 실매매·데몬 경로는 이 CLI 를 쓰지 않는다(크론은 `scripts/*.sh`·`scripts/*.py` 를 직접 부른다).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `app` | `typer.Typer` | `name="gptq"` (`main.py:11-15`) | 콘솔 진입점 |
| `analyze` | 명령 | `(ticker, --news/--no-news, --technicals/--no-technicals)` (`main.py:18-33`) | 자리표시자 출력 |
| `signals` | 명령 | `(--min-confidence/-c=0.7, --ticker/-t, --limit/-l=10)` (`main.py:36-51`) | 자리표시자 출력, `limit` 미사용 |
| `backtest` | 명령 | `(--strategy/-s, --start, --end, --capital/-c=100000)` (`main.py:54-74`) | simnode 아니면 exit 1, 맞으면 자리표시자 출력 |
| `trade` | 명령 | `(--paper/--live, --dry-run)` (`main.py:77-90`) | "Starting LIVE trading..." 출력만, 실행 없음 |
| `portfolio` | 명령 | `()` (`main.py:93-101`) | 자리표시자 |
| `status` | 명령 | `()` (`main.py:104-114`) | 고정 "Connected/Available" 4줄 |
| `version` | 명령 | `()` (`main.py:117-124`) | `daytrade_it.__version__` 출력 |

## 데이터 흐름
- **입력**: 셸 인자. 호출자: `pyproject.toml:75`(`gptq`), `src/daytrade_it/interfaces/cli/__init__.py`(재수출), `tests/unit/shared/test_runtime_host.py:6`·`:49`(CliRunner), README 예시(`README.md:64-66`).
- **처리**: `backtest` 만 `require_backtest_host()`(krx-quant-core 재수출, `src/daytrade_it/shared/runtime_host.py`) → `RuntimeError` 면 stderr 출력 후 `typer.Exit(1)`.
- **출력/부작용**: stdout 텍스트만. DB·네트워크·파일 없음.
- **외부 의존**: `typer`, `daytrade_it.shared.runtime_host`.

## 상태·동시성
없음.

## 에러 처리
`backtest` 에서 `RuntimeError` 만 잡아 종료 코드 1 로 바꾼다(`main.py:64-68`). 다른 명령은 예외 경로가 없다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `main.py:104-114` | `status` 가 DB·Redis·Polygon·OpenAI 를 확인하지 않고 항상 "✅ Connected/Available" 을 출력한다. 운영 점검에 쓰면 거짓 양성이 된다(이 레포의 실제 점검은 `scripts/preopen_check.sh`) | 자리표시자임을 출력에 명시하거나 명령을 지운다 |
| 2 | Low | `main.py:77-90` | `trade --live` 가 "🚀 Starting LIVE trading..." 을 출력하고 아무것도 하지 않는다. 실매매 재개 절차(`data/live_STOP` 삭제 + `--confirm-real`, CLAUDE.md)와 무관한 명령이 "LIVE" 를 표시해 혼동을 준다 | 명령을 지우거나 미구현 오류로 종료한다 |
| 3 | Low | `main.py:20`, `72` | 도움말 예시가 `AAPL`, 통화 표기가 `$` 다(KRX·원화 시스템). README 는 이미 `005930` 으로 안내한다(`README.md:64`) | 문구를 KRX 기준으로 고친다 |
| 4 | Low | `main.py:18-124` | 7개 명령 중 6개가 TODO 자리표시자다. README "인터페이스" 표(`README.md:79`)는 `gptq` CLI 를 기능처럼 소개한다 | README "What's real vs. still a stub" 성격의 표기에 CLI 를 stub 으로 명시한다 |

## 테스트
- `tests/unit/shared/test_runtime_host.py:47-49` — simnode 밖에서 `backtest` 가 0 이 아닌 코드로 끝나는지.
- 비어 있는 시나리오: 나머지 명령(모두 자리표시자라 검증할 동작이 없다), `version`.

## 관련
- `../../../../../../src/daytrade_it/interfaces/cli/__init__.py` — `app` 재수출(5줄)
- `../../../../../../src/daytrade_it/shared/runtime_host.py`
- [`../mcp/tools.py`](../mcp/tools.py.md) — 실제로 동작하는 `backtest` 도구
