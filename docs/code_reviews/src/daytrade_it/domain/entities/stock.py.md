# `src/daytrade_it/domain/entities/stock.py`

> 기준 커밋 `a5f240c` · 135줄 · 계층: domain · 실매매 경로: 간접

## 역할
KRX 시장 구분 enum `Exchange` 와 종목 엔티티 `Stock` 을 둔다(`stock.py:12-135`).
실제로 쓰이는 것은 `Exchange` 뿐이다: 키움 브로커의 호가 반올림(`infrastructure/brokers/kiwoom_broker.py:438`), 코어 종이 브로커(`core_paper_broker.py:152`),
`paper_broker.py:60`, 백테스트(`application/handlers/backtest.py:147`), `domain/services/tick_size.py:20`. `Stock` 클래스는 `src`·`scripts` 에서 생성하는 곳이 없다(검색 0건, 테스트만).
대형/중형/소형주 property 는 의도적으로 `NotImplementedError` 다(`:46-80` 근거 주석).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Exchange` | StrEnum | `KOSPI`, `KOSDAQ`, `KONEX` | `:12-17` |
| `Stock` | Entity | `ticker, name(1..500), exchange, sector(<=200), market_cap(>=0)` | `:20-35` |
| `is_large_cap` / `is_mid_cap` / `is_small_cap` | property | `-> bool` | 항상 `NotImplementedError`(`:82-135`) |

## 데이터 흐름
- **입력**: `Exchange` 값은 호출자가 상수로 넘긴다(키움 주문은 종목 시장과 무관하게 `Exchange.KOSPI` 고정, `kiwoom_broker.py:438`).
- **처리**: 없음(enum·모델 정의).
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`, `value_objects.Ticker`.

## 상태·동시성
없음.

## 에러 처리
시가총액 구분 property 접근 시 `NotImplementedError`(`:92-98` 등). Python 의 `hasattr` 은 `AttributeError` 만 삼키므로 `hasattr(stock, "is_large_cap")` 도 예외를 낸다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:20-35` | `Stock` 엔티티가 런타임에 쓰이지 않는다. 종목 정보는 `QuantAirflowDBClient.get_stock_master`(`infrastructure/external/quant_airflow_db_client.py`)의 `StockInfo` 가 대신한다. | 미사용 표시 또는 제거. `Exchange` 는 유지. |
| 2 | Low | `kiwoom_broker.py:438`, `core_paper_broker.py:152` | 시장 인자가 항상 `KOSPI` 다. 2023-01-25 통합 이후 호가 단위 표가 시장 무관하므로(`domain/services/tick_size.py:28-32`) 현재 결과는 같다. 시장별 규칙이 다시 갈리면 KOSDAQ 종목이 잘못 반올림된다. 이 파일의 결함이 아니라 호출 쪽 관례다. | 종목 마스터의 시장을 넘기게 한다. |

## 테스트
`tests/unit/domain/test_entities.py:22-78`(`TestExchange`, `TestStock`: 시장 값, 동일성, 미구현 property). 부족한 시나리오 없음(미사용 클래스).

## 관련
- [../services/tick_size.py](../services/tick_size.py.md), [../services/cost_model.py](../services/cost_model.py.md)
