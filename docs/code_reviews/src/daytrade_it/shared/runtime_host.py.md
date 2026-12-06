# `src/daytrade_it/shared/runtime_host.py`

> 기준 커밋 `a5f240c` · 14줄 · 계층: shared · 실매매 경로: 아니오

## 역할
krx-quant-core 의 `krx_quant_core.runtime.host` 에서 `BACKTEST_HOST`·`require_backtest_host` 를 다시 내보내는 얇은 재수출이다(`runtime_host.py:12-14`). 백테스트를 simnode 에서만 돌리게 하는 가드이며, 판정 로직은 코어에 있다(CLAUDE.md "얇은 재수출" 의도된 동작). 엔진(`BacktestHandler`) 안이 아니라 진입점(MCP 도구·CLI)에서 부른다(`runtime_host.py:3-7`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `BACKTEST_HOST` | const | `"simnode"` (코어 `runtime/host.py:22`, 설치본 0.7.0) | 허용 호스트명 |
| `require_backtest_host` | function | `() -> None` | `socket.gethostname() != BACKTEST_HOST` 이면 `RuntimeError` (코어 `host.py:39-43`) |

## 데이터 흐름
- **입력**: `interfaces/mcp/tools.py:1361`(MCP 백테스트 도구), `interfaces/cli/main.py:65`(CLI 백테스트).
- **처리**: 코어로 위임.
- **출력/부작용**: 실패 시 `RuntimeError`.
- **외부 의존**: `krx-quant-core==0.7.0`(`pyproject.toml:48`).

## 상태·동시성
없음.

## 에러 처리
자체 처리 없음. 코어가 `RuntimeError` 를 던진다.

## 심층 리뷰
발견 없음(재수출뿐, 로직은 krx-quant-core).

## 테스트
`tests/unit/shared/test_runtime_host.py` — simnode 허용(`:15`), 다른 호스트 거부(`:20`), MCP 도구가 엔진 전에 거부(`:27`), CLI 비정상 종료(`:47`). `tests/conftest.py` 가 호스트명을 패치한다.

## 관련
- `src/daytrade_it/interfaces/mcp/tools.py:1361`, `src/daytrade_it/interfaces/cli/main.py:65`
- krx-quant-core `krx_quant_core/runtime/host.py`
