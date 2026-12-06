# `src/daytrade_it/interfaces/mcp/__init__.py`

> 기준 커밋 `a5f240c` · 27줄 · 계층: interfaces · 실매매 경로: 간접

## 역할
`interfaces.mcp` 패키지 진입점으로, `tools.py` 의 도구 함수 9개와 `get_mcp_tools` 를 재수출만 한다(`__init__.py:3-14`). 로직은 없다. 실매매 경로에서 `from daytrade_it.interfaces.mcp import tools` 가 이 파일을 먼저 실행하므로 간접적으로 걸린다(`src/daytrade_it/application/trading/auto_trader.py:378`, `:387`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `get_mcp_tools` | 재수출 | `tools.get_mcp_tools` | 도구 메타데이터 목록 |
| `analyze_ticker`, `get_news`, `get_signals`, `execute_trade`, `close_position`, `get_portfolio`, `backtest`, `get_system_status`, `get_price_history` | 재수출 | `tools.*` | MCP 도구(상세는 tools 리뷰) |

## 데이터 흐름
- **입력**: 패키지 임포트 시 실행. 호출자: `auto_trader.py:378/387/562`, `scripts/news_signal_poller.py:736`, `src/daytrade_it/application/replay/day_replay.py:43`, `scripts/preopen_check.sh:88`, 테스트(`tests/conftest.py:48`, `tests/unit/conftest.py:19`, `tests/unit/shared/test_killswitch.py:13`).
- **처리**: `tools` 모듈 임포트(`__init__.py:3`) — 이 때 `_tool_registry` 가 채워진다.
- **출력/부작용**: 없음(임포트 부작용은 `tools.py` 의 레지스트리 채움뿐).
- **외부 의존**: `daytrade_it.interfaces.mcp.tools`.

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:3-26` | `tools.__all__` 에 있는 `get_trade_history`·`train_model`·`list_models`·`MCPToolContext`·`get_tool_by_name` 등은 재수출하지 않아 패키지 표면이 `tools.__all__`(`tools.py:1687-1720`)과 어긋난다. 호출자는 모두 `tools` 모듈을 직접 임포트하므로 기능 영향은 없다 | 재수출 목록을 없애거나 `tools.__all__` 과 맞춘다 |

## 테스트
직접 다루는 테스트는 없다. 패키지 임포트는 위 테스트 conftest 들에서 간접 실행된다.

## 관련
- [`tools.py`](tools.py.md), [`mcp_server.py`](mcp_server.py.md)
