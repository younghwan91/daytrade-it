# `src/daytrade_it/infrastructure/brokers/__init__.py`

> 기준 커밋 `a5f240c` · 45줄 · 계층: infrastructure · 실매매 경로: 간접

## 역할
브로커 패키지의 재수출 모음이다. `base` 의 데이터클래스·인터페이스, `factory` 의 `create_broker`/`BrokerFactoryError`, 레거시 `PaperBroker`/`PaperBrokerConfig` 를 내보낸다(`__init__.py:6-45`). 로직은 없다. 실매매 데몬은 이 패키지 경로가 아니라 서브모듈을 직접 임포트하지만(`scripts/news_signal_poller.py:86-87`), 서브모듈을 임포트해도 Python 은 이 `__init__` 을 먼저 실행하므로 간접적으로 항상 로드된다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `Account`, `BrokerInterface`, `Order`, `OrderResult`, `OrderSide`, `OrderStatus`, `OrderStatusEnum`, `OrderType`, `Position`, `Quote` | 재수출 | `base.py` | `:6-17` |
| `BrokerFactoryError`, `create_broker` | 재수출 | `factory.py` | `:18-21` |
| `PaperBroker`, `PaperBrokerConfig` | 재수출 | `paper_broker.py`(레거시) | `:22-25` |

## 데이터 흐름
- **입력**: 없음. 패키지 임포트 시 실행된다. `from daytrade_it.infrastructure.brokers import …` 형태의 직접 임포트는 src·scripts 에서 찾지 못했다(Grep `brokers import`).
- **처리**: 임포트 체인 `factory` → `kiwoom_broker`·`paper_broker` → `domain.services.cost_model`·`tick_size`(krx-quant-core). 즉 어떤 브로커 서브모듈을 임포트해도 키움 어댑터와 레거시 종이 브로커가 함께 로드된다.
- **출력/부작용**: 모듈 로드뿐이다. `kiwoom_client` 는 `kiwoom_broker.py:108-109`(TYPE_CHECKING)와 `factory.py:187`(지연 임포트) 때문에 이 시점에 로드되지 않는다.
- **외부 의존**: krx-quant-core(하위 모듈 경유).

## 상태·동시성
없음.

## 에러 처리
없음. 하위 모듈 임포트 실패는 그대로 전파된다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:22-45` | 런타임에서 쓰지 않는 레거시 `PaperBroker` 를 공개 API 로 내보낸다. 실제로 쓰는 `KiwoomBroker`·`CorePaperBroker`·`SimBroker`·`MinuteBar` 는 내보내지 않는다. 패키지 표면이 실제 사용과 어긋난다. | 실사용 클래스를 내보내고 레거시는 빼거나 legacy 로 표시한다. |

## 테스트
이 파일을 직접 겨냥한 테스트는 없다. 서브모듈을 임포트하는 모든 테스트(`tests/unit/infrastructure/test_*broker*.py`)가 간접적으로 실행한다.

## 관련
- `src/daytrade_it/infrastructure/brokers/base.py`, `factory.py`, `paper_broker.py`
