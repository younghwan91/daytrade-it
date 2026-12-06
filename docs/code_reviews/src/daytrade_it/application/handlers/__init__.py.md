# `src/daytrade_it/application/handlers/__init__.py`

> 기준 커밋 `a5f240c` · 142줄 · 계층: application · 실매매 경로: 아니오

## 역할
`application.handlers` 패키지 초기화 파일이다. `backtest` 모듈은 정상 import 하고(`__init__.py:7-13`), import 가 깨진 레거시 핸들러 3개(`news_analysis`·`signal_generation`·`trade_execution`)는 `_optional_import` 로 감싸 실패해도 패키지가 살아 있게 한다(`__init__.py:53-75`, `__init__.py:91-118`). 실패한 이름은 `_BROKEN_NAMES` 에 기록하고 모듈 `__getattr__` 이 접근 시 원인을 연결한 `ImportError` 를 던진다(`__init__.py:77-88`). 사실상 `backtest` 를 살리기 위한 우회 장치다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `BacktestCommand`·`BacktestHandler`·`BacktestMetrics`·`BacktestResult`·`BacktestTrade` | 재수출 | — | `handlers/backtest.py` 에서 (`__init__.py:7-13`) |
| `AnalyzeNewsCommand`·`NewsAnalysisHandler`·`NewsAnalysisResult` | 조건부 재수출 | — | `news_analysis` import 성공 시에만 바인딩 (`__init__.py:91-95`) |
| `GenerateSignalCommand`·`SignalGenerationConfig`·`SignalGenerationHandler`·`SignalGenerationResult` | 조건부 재수출 | — | (`__init__.py:97-106`) |
| `ExecuteTradeCommand`·`ManualTradeCommand`·`PositionSizingConfig`·`TradeExecutionHandler`·`TradeExecutionResult` | 조건부 재수출 | — | (`__init__.py:108-118`) |
| `__getattr__` | 모듈 함수 | `(name) -> object` | 깨진 이름이면 `ImportError`, 아니면 `AttributeError` (`__init__.py:77-88`) |
| `__all__` | 리스트 | 17개 이름 | 깨진 이름까지 모두 포함 (`__init__.py:120-142`) |

## 데이터 흐름
- **입력**: 패키지 import 시 실행된다. 실사용 import 는 `from daytrade_it.application.handlers.backtest import …` 형태다(`interfaces/mcp/tools.py:1260`, `tools.py:1367`, `scripts/research/backtest_smoke.py:30`, `tests/unit/application/handlers/test_backtest_handler.py`, `tests/integration/test_backtest_real_data_integration.py:24`). 하위 모듈 import 도 이 `__init__` 을 먼저 실행한다.
- **처리**: `importlib.import_module` 시도(`__init__.py:64`) → `ImportError` 면 structlog WARNING 후 `_BROKEN_NAMES` 기록(`__init__.py:65-73`) → 성공한 이름만 `globals().update`(`__init__.py:95`, `106`, `118`).
- **출력/부작용**: 모듈 전역 바인딩, 프로세스마다 import 실패 WARNING 로그 최대 3건.
- **외부 의존**: `structlog`, `importlib`.

## 상태·동시성
모듈 전역 `_BROKEN_NAMES` dict 가 import 시 1회 채워진다. 이후 변경 없음.

## 에러 처리
`ImportError`(하위 `ModuleNotFoundError` 포함)만 잡는다(`__init__.py:65`). 하위 모듈 최상위에서 다른 예외(`AttributeError`·`NameError` 등)가 나면 패키지 import 전체가 실패한다. 깨진 이름 접근은 `ImportError ... from <원인>` 으로 연결된다(`__init__.py:82-87`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `__init__.py:91-118` | 세 레거시 모듈은 현재 코드 기준 모두 import 가 실패한다: `news_analysis.py:18`(`SentimentAnalysis` 가 `domain/entities/news.py` 에 없음)·`:19`(`NewsAnalyzedEvent` 없음, 실제 클래스는 `NewsAnalyzed` `domain/events/trading_events.py:17`), `signal_generation.py:23`(`SignalGeneratedEvent` 없음, 실제 `SignalGenerated` `trading_events.py:39`), `trade_execution.py:20`(`TradeExecutedEvent` 없음, 실제 `TradeExecuted` `trading_events.py:75`)·`:21`(`Money`·`Quantity` 가 `domain/value_objects/__init__.py` 에 없음). 결과적으로 이 패키지의 공개 이름 17개 중 12개가 항상 접근 불가다. | 세 모듈을 삭제하거나(호출자 없음) 고칠 것인지 결정한다. 남긴다면 `__all__` 에서 빼고 "레거시, import 불가" 로 표시한다. |
| 2 | Low | `__init__.py:24-25` | NOTE 는 `trade_execution.py` 가 "이 패키지의 import 순서 때문에 전이적으로" 깨진다고 적었지만, 실제로는 자체 import(`trade_execution.py:20-21`)가 깨져 있다. | NOTE 를 실제 원인으로 고친다. |
| 3 | Low | `__init__.py:120-142` | `__all__` 이 깨진 이름을 포함하므로 `from daytrade_it.application.handlers import *` 는 `__getattr__` 의 `ImportError` 로 실패한다. | 성공한 이름만 `__all__` 에 넣는다. |
| 4 | Low | `__init__.py:65` | `# pragma: no cover` 가 붙은 분기가 현재는 매번 실행되는 분기다(3개 모두 실패). 커버리지 측정이 실제와 반대로 표시된다. | pragma 를 지운다. |
| 5 | Low | `__init__.py:66-70` | `backtest` 만 쓰는 프로세스(MCP `backtest` 도구, 스모크 스크립트)도 매번 WARNING 3건을 남긴다. | 1번을 해결하면 사라진다. |

## 테스트
`__getattr__`·`_BROKEN_NAMES` 를 직접 검사하는 테스트는 없다. `tests/unit/application/handlers/test_backtest_handler.py` 가 패키지를 import 하므로 패키지 초기화가 예외 없이 끝나는 것만 간접 확인된다. 깨진 이름 접근 시 `ImportError` 연결 시나리오가 비어 있다.

## 관련
- [`backtest.py`](backtest.py.md), [`news_analysis.py`](news_analysis.py.md), [`signal_generation.py`](signal_generation.py.md), [`trade_execution.py`](trade_execution.py.md)
- `src/daytrade_it/domain/events/trading_events.py`, `src/daytrade_it/domain/value_objects/__init__.py`
