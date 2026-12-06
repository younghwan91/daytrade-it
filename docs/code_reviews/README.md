# 파일별 심층 코드 리뷰

> 기준 커밋 `a5f240c` (2026-12-06). 소스 파일 하나에 문서 하나가 대응한다 (#14 에서 지운 모듈 35개의 문서는 함께 지웠다):
> `docs/code_reviews/<원본 경로>.md`. 대상은 `src/daytrade_it/` 의 25줄 이상 모듈 전부(얇은 재수출 `shared/runtime_host.py` 포함)와
> 라이브·게이트 경로 스크립트 7개다. 25줄 미만 패키지 `__init__.py`(독스트링·재수출만)는 뺐다.

각 문서는 같은 절을 가진다: 역할 · 공개 API · 데이터 흐름(입력/처리/출력·부작용/외부 의존) · 상태·동시성 · 에러 처리 ·
심층 리뷰(심각도별 발견) · 테스트 · 관련. 줄 번호는 기준 커밋 기준이라 이후 커밋에서 어긋날 수 있다.

시스템 전체 흐름은 [`ARCHITECTURE.md`](../../ARCHITECTURE.md), 등급을 매겨 정리한 결함 목록과 패치 로드맵은
[`AUDIT_MASTER.md`](../../AUDIT_MASTER.md)를 본다. 여기서 High 로 적힌 4건은 모두 AUDIT_MASTER 에 올렸다
(A-02, A-16, A-17, A-18). ML 라벨 불일치 A-19 의 High 2건은 `application/ml` 을 지우면서 문서와 함께 사라졌다.

## 색인

발견 건수는 각 문서 "심층 리뷰" 표의 행 수다. 합계: Critical 0 · High 4 · Medium 45 · Low 227.

| 파일 | Critical | High | Medium | Low |
|---|---|---|---|---|
| [`scripts/eval/costs.py`](scripts/eval/costs.py.md) | 0 | 0 | 0 | 2 |
| [`scripts/eval/forward_gate.py`](scripts/eval/forward_gate.py.md) | 0 | 0 | 1 | 3 |
| [`scripts/eval/krx_session.py`](scripts/eval/krx_session.py.md) | 0 | 0 | 0 | 2 |
| [`scripts/eval/replay_parity.py`](scripts/eval/replay_parity.py.md) | 0 | 0 | 1 | 4 |
| [`scripts/news_signal_daemon.sh`](scripts/news_signal_daemon.sh.md) | 0 | 0 | 0 | 4 |
| [`scripts/news_signal_poller.py`](scripts/news_signal_poller.py.md) | 0 | 0 | 3 | 4 |
| [`scripts/preopen_check.sh`](scripts/preopen_check.sh.md) | 0 | 0 | 1 | 4 |
| [`src/daytrade_it/application/handlers/__init__.py`](src/daytrade_it/application/handlers/__init__.py.md) | 0 | 0 | 1 | 4 |
| [`src/daytrade_it/application/handlers/backtest.py`](src/daytrade_it/application/handlers/backtest.py.md) | 0 | 1 | 1 | 6 |
| [`src/daytrade_it/application/news/mention_prefilter.py`](src/daytrade_it/application/news/mention_prefilter.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/application/replay/day_replay.py`](src/daytrade_it/application/replay/day_replay.py.md) | 0 | 0 | 1 | 4 |
| [`src/daytrade_it/application/replay/events.py`](src/daytrade_it/application/replay/events.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/application/replay/prev_close.py`](src/daytrade_it/application/replay/prev_close.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/application/research/forward_gate.py`](src/daytrade_it/application/research/forward_gate.py.md) | 0 | 0 | 1 | 3 |
| [`src/daytrade_it/application/signals/entry_filter.py`](src/daytrade_it/application/signals/entry_filter.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/application/signals/news_entry.py`](src/daytrade_it/application/signals/news_entry.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/application/trading/auto_trader.py`](src/daytrade_it/application/trading/auto_trader.py.md) | 0 | 1 | 2 | 4 |
| [`src/daytrade_it/domain/entities/base.py`](src/daytrade_it/domain/entities/base.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/entities/news.py`](src/daytrade_it/domain/entities/news.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/entities/position.py`](src/daytrade_it/domain/entities/position.py.md) | 0 | 0 | 2 | 2 |
| [`src/daytrade_it/domain/entities/signal.py`](src/daytrade_it/domain/entities/signal.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/domain/entities/stock.py`](src/daytrade_it/domain/entities/stock.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/entities/trade.py`](src/daytrade_it/domain/entities/trade.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/domain/services/__init__.py`](src/daytrade_it/domain/services/__init__.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/services/cost_model.py`](src/daytrade_it/domain/services/cost_model.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/domain/services/krx_session.py`](src/daytrade_it/domain/services/krx_session.py.md) | 0 | 0 | 1 | 1 |
| [`src/daytrade_it/domain/services/risk_gate.py`](src/daytrade_it/domain/services/risk_gate.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/domain/services/risk_manager.py`](src/daytrade_it/domain/services/risk_manager.py.md) | 0 | 0 | 2 | 4 |
| [`src/daytrade_it/domain/services/signal_generator.py`](src/daytrade_it/domain/services/signal_generator.py.md) | 0 | 0 | 1 | 5 |
| [`src/daytrade_it/domain/services/tick_size.py`](src/daytrade_it/domain/services/tick_size.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/domain/value_objects/base.py`](src/daytrade_it/domain/value_objects/base.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/value_objects/confidence.py`](src/daytrade_it/domain/value_objects/confidence.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/value_objects/percentage.py`](src/daytrade_it/domain/value_objects/percentage.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/domain/value_objects/price.py`](src/daytrade_it/domain/value_objects/price.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/domain/value_objects/sentiment.py`](src/daytrade_it/domain/value_objects/sentiment.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/value_objects/ticker.py`](src/daytrade_it/domain/value_objects/ticker.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/domain/value_objects/volume.py`](src/daytrade_it/domain/value_objects/volume.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/infrastructure/brokers/__init__.py`](src/daytrade_it/infrastructure/brokers/__init__.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/infrastructure/brokers/base.py`](src/daytrade_it/infrastructure/brokers/base.py.md) | 0 | 0 | 0 | 7 |
| [`src/daytrade_it/infrastructure/brokers/core_paper_broker.py`](src/daytrade_it/infrastructure/brokers/core_paper_broker.py.md) | 0 | 0 | 1 | 3 |
| [`src/daytrade_it/infrastructure/brokers/factory.py`](src/daytrade_it/infrastructure/brokers/factory.py.md) | 0 | 0 | 1 | 4 |
| [`src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`](src/daytrade_it/infrastructure/brokers/kiwoom_broker.py.md) | 0 | 0 | 4 | 6 |
| [`src/daytrade_it/infrastructure/brokers/paper_broker.py`](src/daytrade_it/infrastructure/brokers/paper_broker.py.md) | 0 | 0 | 0 | 7 |
| [`src/daytrade_it/infrastructure/brokers/sim_broker.py`](src/daytrade_it/infrastructure/brokers/sim_broker.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/infrastructure/external/__init__.py`](src/daytrade_it/infrastructure/external/__init__.py.md) | 0 | 0 | 1 | 1 |
| [`src/daytrade_it/infrastructure/external/anthropic_client.py`](src/daytrade_it/infrastructure/external/anthropic_client.py.md) | 0 | 0 | 3 | 3 |
| [`src/daytrade_it/infrastructure/external/dart_client.py`](src/daytrade_it/infrastructure/external/dart_client.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/infrastructure/external/dart_disclosure_db.py`](src/daytrade_it/infrastructure/external/dart_disclosure_db.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/infrastructure/external/openai_client.py`](src/daytrade_it/infrastructure/external/openai_client.py.md) | 0 | 0 | 1 | 3 |
| [`src/daytrade_it/infrastructure/external/prompts.py`](src/daytrade_it/infrastructure/external/prompts.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/infrastructure/external/quant_airflow_db_client.py`](src/daytrade_it/infrastructure/external/quant_airflow_db_client.py.md) | 0 | 0 | 0 | 5 |
| [`src/daytrade_it/infrastructure/external/toss_news_client.py`](src/daytrade_it/infrastructure/external/toss_news_client.py.md) | 0 | 0 | 3 | 1 |
| [`src/daytrade_it/infrastructure/persistence/__init__.py`](src/daytrade_it/infrastructure/persistence/__init__.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/infrastructure/persistence/base_repository.py`](src/daytrade_it/infrastructure/persistence/base_repository.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/infrastructure/persistence/database.py`](src/daytrade_it/infrastructure/persistence/database.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/infrastructure/persistence/models.py`](src/daytrade_it/infrastructure/persistence/models.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/infrastructure/persistence/repositories.py`](src/daytrade_it/infrastructure/persistence/repositories.py.md) | 0 | 0 | 1 | 3 |
| [`src/daytrade_it/infrastructure/persistence/unit_of_work.py`](src/daytrade_it/infrastructure/persistence/unit_of_work.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/interfaces/api/__init__.py`](src/daytrade_it/interfaces/api/__init__.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/interfaces/api/dependencies.py`](src/daytrade_it/interfaces/api/dependencies.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/interfaces/api/main.py`](src/daytrade_it/interfaces/api/main.py.md) | 0 | 0 | 1 | 5 |
| [`src/daytrade_it/interfaces/api/middleware.py`](src/daytrade_it/interfaces/api/middleware.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/interfaces/api/routers/news.py`](src/daytrade_it/interfaces/api/routers/news.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/interfaces/api/routers/portfolio.py`](src/daytrade_it/interfaces/api/routers/portfolio.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/interfaces/api/routers/signals.py`](src/daytrade_it/interfaces/api/routers/signals.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/interfaces/api/routers/trades.py`](src/daytrade_it/interfaces/api/routers/trades.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/interfaces/api/schemas.py`](src/daytrade_it/interfaces/api/schemas.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/interfaces/cli/main.py`](src/daytrade_it/interfaces/cli/main.py.md) | 0 | 0 | 1 | 3 |
| [`src/daytrade_it/interfaces/mcp/__init__.py`](src/daytrade_it/interfaces/mcp/__init__.py.md) | 0 | 0 | 0 | 1 |
| [`src/daytrade_it/interfaces/mcp/mcp_server.py`](src/daytrade_it/interfaces/mcp/mcp_server.py.md) | 0 | 1 | 2 | 5 |
| [`src/daytrade_it/interfaces/mcp/tools.py`](src/daytrade_it/interfaces/mcp/tools.py.md) | 0 | 0 | 5 | 7 |
| [`src/daytrade_it/shared/config/__init__.py`](src/daytrade_it/shared/config/__init__.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/shared/config/settings.py`](src/daytrade_it/shared/config/settings.py.md) | 0 | 0 | 1 | 7 |
| [`src/daytrade_it/shared/errors/__init__.py`](src/daytrade_it/shared/errors/__init__.py.md) | 0 | 0 | 0 | 2 |
| [`src/daytrade_it/shared/errors/error_codes.py`](src/daytrade_it/shared/errors/error_codes.py.md) | 0 | 0 | 0 | 3 |
| [`src/daytrade_it/shared/errors/exceptions.py`](src/daytrade_it/shared/errors/exceptions.py.md) | 0 | 0 | 0 | 4 |
| [`src/daytrade_it/shared/killswitch.py`](src/daytrade_it/shared/killswitch.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/shared/logging/__init__.py`](src/daytrade_it/shared/logging/__init__.py.md) | 0 | 0 | 0 | 0 |
| [`src/daytrade_it/shared/logging/logger.py`](src/daytrade_it/shared/logging/logger.py.md) | 0 | 1 | 2 | 3 |
| [`src/daytrade_it/shared/runtime_host.py`](src/daytrade_it/shared/runtime_host.py.md) | 0 | 0 | 0 | 0 |
