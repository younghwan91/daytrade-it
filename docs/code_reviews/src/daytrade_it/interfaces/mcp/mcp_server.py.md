# `src/daytrade_it/interfaces/mcp/mcp_server.py`

> 기준 커밋 `a5f240c` · 587줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`tools.py` 의 도구 레지스트리를 stdio JSON-RPC 2.0 으로 노출하는 손수 구현한 MCP 서버다(공식 `mcp` SDK 를 쓰지 않는다). gpt-quant-v2 에서 온 코드로 서버 이름·버전이 `gpt-quant-v2`/`1.0.0` 이다(`mcp_server.py:64-65`). `create_server` 는 OpenAI 클라이언트만 선택적으로 주입하고 broker·리포지토리를 주입하지 않으므로(`mcp_server.py:552-567`), 이 서버로는 `execute_trade`·`close_position`·`get_portfolio` 가 "must be configured" 로 실패하고 조회 도구는 빈 결과를 낸다. 크론·데몬·스크립트에서 이 모듈을 띄우는 곳은 없다(Grep: `mcp_server` 참조는 `docs/mcp/README.md`·`README*.md`·`tools.py` 독스트링뿐).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MCPErrorCode` | IntEnum | JSON-RPC 표준(-32700~-32603) + MCP 확장(-32001~-32006) (`mcp_server.py:44-60`) | 오류 코드 |
| `MCP_PROTOCOL_VERSION`, `SERVER_NAME`, `SERVER_VERSION` | 상수 | `"2024-11-05"`, `"gpt-quant-v2"`, `"1.0.0"` (`mcp_server.py:63-65`) | 협상 값(클라이언트 요청과 무관하게 고정) |
| `MCPError` | dataclass(Exception) | `(code, message, data=None)`, `to_dict()` (`mcp_server.py:68-84`) | JSON-RPC error 객체 |
| `MCPRequest` | dataclass | `(jsonrpc, method, id=None, params={})` (`mcp_server.py:87-94`) | 파싱된 요청 |
| `MCPResponse` | dataclass | `(jsonrpc="2.0", id, result, error)`, `to_dict()` (`mcp_server.py:97-116`) | 응답 |
| `MCPServer` | class | `__init__(context=None, name, version)`, `run()`, `handle_request(str) -> MCPResponse\|None` (`mcp_server.py:124-522`) | 메서드 `initialize`·`initialized`·`tools/list`·`tools/call`·`ping`·`shutdown` 처리 |
| `create_server` | function | `(openai_api_key: str\|None=None) -> MCPServer` (`mcp_server.py:530-569`) | 새 `MCPToolContext` 를 만들어 전역 싱글턴으로 설정 |
| `main` | async function | `() -> None` (`mcp_server.py:572-583`) | 환경 변수 `OPENAI_API_KEY`/`GPTQ_OPENAI_API_KEY` 로 서버 생성 후 `run()` |

## 데이터 흐름
- **입력**: `python -m daytrade_it.interfaces.mcp.mcp_server`(`mcp_server.py:586-587`)로 실행된 프로세스의 stdin 한 줄당 JSON-RPC 요청 하나. 호출자 코드는 레포에 없다. `docs/mcp/README.md:444`·`:492` 는 옛 경로 `gpt_quant_v2.interfaces.mcp.mcp_server` 를 안내한다.
- **처리**: `run()` 이 stdin/stdout 파이프를 asyncio 스트림으로 연결(`mcp_server.py:179-188`) → 줄 단위 `readline` → `handle_request` → `_parse_request`(JSON·`jsonrpc=="2.0"`·`method` 문자열 검증, `mcp_server.py:276-320`) → 핸들러 디스패치(`mcp_server.py:239-256`).
  - `tools/list`: `tools.get_mcp_tools()` 의 파라미터 타입 문자열을 JSON Schema 타입으로 매핑(`mcp_server.py:369-425`).
  - `tools/call`: `get_tool_by_name` → `await tool_func(**arguments)` → pydantic 이면 `model_dump(mode="json")`, 리스트면 항목별 → `{"content":[{"type":"text","text": json.dumps(...)}], "isError": False}` (`mcp_server.py:427-489`).
- **출력/부작용**: stdout 에 JSON-RPC 응답 한 줄씩. `MCPToolContext.set_instance(context)` 로 전역 싱글턴 교체(`mcp_server.py:567`). 구조화 로그(아래 #1 참고 — 같은 stdout).
- **외부 의존**: `daytrade_it.interfaces.mcp.tools`, `daytrade_it.shared.logging.get_logger`, 선택적으로 `infrastructure.external.openai_client`. 환경 변수 `OPENAI_API_KEY`, `GPTQ_OPENAI_API_KEY`.

## 상태·동시성
- `_initialized` 플래그는 설정만 되고 어디서도 검사하지 않는다(`mcp_server.py:152`, `341`) — `initialize` 전에도 `tools/call` 이 동작한다.
- `_request_id` 는 쓰이지 않는다(`mcp_server.py:153`).
- 요청은 한 줄씩 순차 처리한다. 긴 `backtest` 동안 `ping` 등 다른 요청이 막힌다.
- `asyncio.get_event_loop()` 를 코루틴 안에서 부른다(`mcp_server.py:181-187`) — 3.12 에서 동작은 하나 `get_running_loop()` 가 맞다.

## 에러 처리
- 파싱 오류 → `PARSE_ERROR`/`INVALID_REQUEST`, id 없이 응답(`mcp_server.py:236-237`).
- 미지원 메서드 → `METHOD_NOT_FOUND` (`mcp_server.py:240-247`).
- 도구의 `ValueError` → `INVALID_TOOL_INPUT`(-32006), 그 밖의 예외 → `TOOL_EXECUTION_ERROR`(-32002). 둘 다 `MCPError` 로 다시 던져 `handle_request` 가 JSON-RPC error 로 바꾼다(`mcp_server.py:491-513`, `258-259`). 도구 실패를 MCP 관례인 `isError: true` 결과가 아닌 프로토콜 오류로 보낸다.
- 예상 밖 예외는 `INTERNAL_ERROR` 에 `traceback` 전문을 `data` 로 실어 보낸다(`mcp_server.py:260-274`).
- `run()` 루프의 예외는 id 없는 오류 응답으로 내보내고 계속 돈다(`mcp_server.py:210-219`). 재시도·타임아웃 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `mcp_server.py:36`, `mcp_server.py:165`, `177`, `441`, `475` | `get_logger` 가 첫 호출에서 `configure_logging()` 기본값(INFO, JSON)을 적용하고 루트 핸들러를 `logging.StreamHandler(sys.stdout)` 으로 단다(`src/daytrade_it/shared/logging/logger.py:175`, `:228-230`). stdio MCP 서버에서 stdout 은 JSON-RPC 전용 채널인데 "MCP Server initialized", "Tool call requested" 같은 로그 줄이 응답 사이에 섞인다. 클라이언트별 처리(무시/연결 종료)는 (미확인)이나 프로토콜 위반이다 | 서버 시작 시 로깅 핸들러를 `sys.stderr` 로 재구성하거나 `configure_logging` 에 스트림 인자를 추가한다. stdout 에 JSON-RPC 이외 출력이 없음을 검증하는 테스트를 둔다 |
| 2 | Medium | `mcp_server.py:383-403` | `tools.get_mcp_tools()` 가 문자열 어노테이션 때문에 타입을 해석하지 못해(`tools.py:9`, `tools.py:1636-1643`, 상세는 tools 리뷰 #1) 모든 파라미터가 `"type": "string"`·빈 `description` 으로 광고된다. int/float/bool/list 인자가 문자열로 들어와 도구가 오동작한다 | `tools.py` 쪽 수정 후 `tools/list` 출력 스냅숏 테스트를 추가한다 |
| 3 | Medium | `mcp_server.py:156-163`, `239-247`, `253-254` | MCP 2024-11-05 의 초기화 완료 알림 메서드명은 `notifications/initialized` 인데 핸들러는 `initialized` 로 등록돼 있다(스펙 메서드명은 (미확인)이나 SDK 클라이언트 관례). 미등록 메서드는 알림(id 없음)이어도 `METHOD_NOT_FOUND` 응답을 보낸다 — JSON-RPC 2.0 은 알림에 응답하지 않아야 한다. 같은 이유로 핸들러 예외도 알림에 응답한다(`mcp_server.py:258-274`) | 알림(id 없음)은 결과·오류와 무관하게 응답하지 않게 하고 `notifications/*` 메서드를 무시 처리한다 |
| 4 | Low | `mcp_server.py:349-360` | `resources`·`prompts`·`logging` 능력을 광고하지만 `resources/list`·`prompts/list` 핸들러가 없어 `METHOD_NOT_FOUND` 가 난다 | 실제로 지원하는 `tools` 만 광고한다 |
| 5 | Low | `mcp_server.py:433`, `444`, `94`, `318-319` | `params` 가 배열(JSON-RPC 위치 인자)이거나 `arguments` 가 `null` 이면 `.get`/`.keys()` 에서 `AttributeError` → `INTERNAL_ERROR` | 타입 검사 후 `INVALID_PARAMS` 로 응답한다 |
| 6 | Low | `mcp_server.py:272` | 내부 오류 응답에 전체 traceback 을 실어 클라이언트에 보낸다 | 로그에만 남기고 응답에는 오류 유형만 싣는다 |
| 7 | Low | `mcp_server.py:517` | `datetime.utcnow()` 는 3.12 에서 deprecated, 시간대 없는 값 | `datetime.now(UTC)` |
| 8 | Low | `mcp_server.py:552-567`, `577` | 서버 컨텍스트가 OpenAI 키만 받는다. 이 레포의 뉴스 판정은 Anthropic(`infrastructure/external/anthropic_client.py`)이고 broker·리포지토리 주입 경로가 없어 대부분 도구가 실사용 불가다. `README.md:79` 는 MCP 서버를 인터페이스로 소개한다 | 레거시임을 문서에 명시하거나 `MCPToolContext.from_container` 경로를 배선한다 |

## 테스트
- 이 모듈을 import 하는 테스트는 없다(Grep `mcp_server`/`MCPServer` in `tests/` → 0건). `handle_request`·`tools/list` 스키마 변환·알림 처리·stdout 오염 모두 미검증.

## 관련
- [`tools.py`](tools.py.md) — 도구 정의·레지스트리
- [`__init__.py`](__init__.py.md)
- `../../../../../../src/daytrade_it/shared/logging/logger.py` — stdout 핸들러
- `../../../../../../docs/mcp/README.md` — 실행 안내(낡은 `gpt_quant_v2` 경로)
