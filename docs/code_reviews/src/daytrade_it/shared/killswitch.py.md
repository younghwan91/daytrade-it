# `src/daytrade_it/shared/killswitch.py`

> 기준 커밋 `a5f240c` · 32줄 · 계층: shared · 실매매 경로: 예

## 역할
정지 파일(`data/live_STOP`, 종이매매는 `data/paper_STOP`)이 있는지 판정하는 함수 하나를 제공한다(`killswitch.py:29-32`). 판정은 krx-quant-core `KillSwitch` 에 `sticky_stop_file=False` 로 위임한다 — 파일이 있는 동안만 신규 주문을 막고 지우면 바로 풀리는 daytrade-it 규약이다(`killswitch.py:3-8`). 세 실행 경로(MCP `execute_trade`, `AutoTrader`, 뉴스 폴러)가 이 함수 하나를 본다. `data/live_STOP` 킬 스위치는 의도된 동작이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `stop_file_active` | function | `(stop_file: str \| Path) -> bool` (`:29-32`) | 지금 파일이 있으면 True |

## 데이터 흐름
- **입력**: `scripts/news_signal_poller.py:136`(`KILL_SWITCH_PATH`), `application/trading/auto_trader.py:389`(`tools._KILL_SWITCH_PATH`), `interfaces/mcp/tools.py:877`(`_KILL_SWITCH_PATH`). 경로는 호출 시점의 모듈 전역에서 읽어 넘긴다(폴러가 `--paper` 에서 경로를 바꿔 끼우기 때문, `killswitch.py:9-13`).
- **처리**: `KillSwitch(KillSwitchConfig(stop_file=…, sticky_stop_file=False))` 생성(`:31`) → `check(datetime.now(KST).date())`(`:32`) → 코어가 `Path(sf).exists()` 로 판정(코어 `risk/killswitch.py:163-165`, 설치본 0.7.0) → 사유 문자열(`"manual_stop"`)이면 True.
- **출력/부작용**: 반환값만. 파일 stat 1회.
- **외부 의존**: `krx_quant_core.risk.killswitch`(`krx-quant-core==0.7.0`, `pyproject.toml:48`), `zoneinfo` `Asia/Seoul`.

## 상태·동시성
호출마다 새 `KillSwitch` 를 만들어 상태가 남지 않는다(비고정 규약과 일치). 전역 상태는 KST `ZoneInfo` 상수뿐(`:26`).

## 에러 처리
자체 처리 없음. `Path.exists()` 는 파일 없음 계열 오류는 False 로 돌려주고, 권한 오류 등은 예외로 올린다(Python 표준 동작). 예외 시 호출자에 따라 주문 경로가 멈춘다(fail-closed 여부는 호출자 소관, 미확인).

## 심층 리뷰
발견 없음. 빈 경로 문자열(`""`)이면 코어가 `bool(sf)` 로 꺼진 것으로 본다(코어 `risk/killswitch.py:165`) — 호출자 3곳은 모두 고정 `Path` 를 넘기므로 해당 없음.

## 테스트
`tests/unit/shared/test_killswitch.py` — 존재/부재(`:17-21`), 비고정 재개(`:24-30`), 코어 사유 `manual_stop`(`:33-39`), 세 호출부가 호출 시점의 전역 경로를 읽는지(`:42-60`). 권한 오류 시 동작은 다루지 않는다.

## 관련
- `scripts/news_signal_poller.py:136`, `src/daytrade_it/application/trading/auto_trader.py:389`, `src/daytrade_it/interfaces/mcp/tools.py:877`
- krx-quant-core `krx_quant_core/risk/killswitch.py`
