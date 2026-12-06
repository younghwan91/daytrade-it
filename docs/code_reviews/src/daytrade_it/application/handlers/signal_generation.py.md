# `src/daytrade_it/application/handlers/signal_generation.py`

> 기준 커밋 `a5f240c` · 449줄 · 계층: application · 실매매 경로: 아니오 (import 불가)

## 역할
gpt-quant-v2 의 복합 신호 생성 핸들러다. 뉴스 감성·Polygon 분봉 모멘텀·ML 예측 세 구성요소를 가중 투표(0.4/0.3/0.3)로 합쳐 `TradingSignal` 을 만들고 저장·발행한다(`signal_generation.py:81-92`, `386-445`). 최상위 import `SignalGeneratedEvent`(`signal_generation.py:23`)가 `domain/events/trading_events.py` 에 없어(실제 이름 `SignalGenerated` `:39`) 모듈이 import 되지 않고, `handlers/__init__.py:97-106` 이 이를 삼킨다. 호출자가 없다. 현행 신호 경로는 `application/signals`(예: `entry_filter.py`)와 뉴스 데몬이다. 죽은 레거시 코드다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `GenerateSignalCommand` | dataclass | `ticker, use_news=True, use_price=True, use_ml=True, min_confidence=0.6, correlation_id=None` | (`signal_generation.py:38-47`) |
| `SignalGenerationConfig` | dataclass | 감성 ±0.3, 최소 기사 2, 모멘텀 60분·±0.5%, ML 0.7, 만료 4시간 | (`signal_generation.py:50-68`) |
| `SignalGenerationResult` | dataclass | `ticker, signal, components, reason` | (`signal_generation.py:71-78`) |
| `SignalGenerationHandler` | 클래스 | `__init__(news_repository, signal_repository, polygon_client, feature_engineer, pubsub, config=None)` | (`signal_generation.py:94-110`) |
| `SignalGenerationHandler.handle` | async 메서드 | `(command) -> SignalGenerationResult` | (`signal_generation.py:112-237`) |
| `SignalGenerationHandler.set_model` | 메서드 | `(model) -> None` | ML 모델 주입 (`signal_generation.py:447-449`) |

## 데이터 흐름
- **입력**: 호출자 없음(Grep `SignalGenerationHandler`·`GenerateSignalCommand` 결과 이 파일과 `handlers/__init__.py` 뿐).
- **처리**: 구성요소 작업을 `asyncio.gather(..., return_exceptions=True)` 로 병렬 실행(`signal_generation.py:132-141`) → 실패 구성요소는 방향 None·신뢰도 0 으로 대체(`:144-167`) → `_combine_signals`(`:386-445`) → 신뢰도 임계·방향 확인(`:174-193`) → `TradingSignal` 생성(만료 now+4h, `:196-209`) → `signal_repo.save`(`:212`) → `signals.{ticker}`·`signals.all` 발행(`:215-223`).
  - 뉴스: 최근 24시간 20건, 평균 감성 × `min(n/10,1)`(`:239-279`).
  - 모멘텀: Polygon 분봉 60개, 1/5/10분 수익률 가중합, 거래량 비율로 신뢰도(`:285-334`).
  - ML: `_ml_model` 이 None 이면 즉시 방향 없음(`:348-349`). 기본값이 None 이고(`:110`) `set_model` 호출자가 없다.
- **출력/부작용**: DB 저장(`SignalRepository`), Redis 두 채널 발행, Polygon 네트워크 호출.
- **외부 의존**: `NewsRepository`, `SignalRepository`, `PolygonClient`, `FeatureEngineer`, `RedisPubSub`(TYPE_CHECKING; `infrastructure/messaging/redis_pubsub` 모듈은 저장소에 없음).

## 상태·동시성
`_ml_model` 가변 필드(`signal_generation.py:110`). 구성요소 조회는 `gather` 병렬이다. 락 없음.

## 에러 처리
구성요소 내부 예외는 로그 후 다시 던지고(`:281-283`, `:336-338`, `:382-384`), `gather(return_exceptions=True)` 가 받아 해당 구성요소를 0 으로 처리한다. 저장·발행 예외는 전파한다. 재시도 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `signal_generation.py:23` | `SignalGeneratedEvent` 가 존재하지 않아 모듈 import 가 실패한다(실제 `SignalGenerated`, `domain/events/trading_events.py:39`). `handlers/__init__.py` 가 이를 숨긴다. | 호출자가 없으므로 파일을 지운다. 남긴다면 import 를 고치고 import 스모크 테스트를 단다. |
| 2 | Low | `signal_generation.py:401-418` | 정규화 분모 `total_weight` 에 방향이 있는 구성요소의 가중치만 더한다. 구성요소 하나만 방향을 내면 가중치가 약분되어 그 구성요소의 신뢰도가 그대로 최종 신뢰도가 된다. 세 소스가 모두 동의한 경우와 하나만 낸 경우가 같은 점수를 받는다. | 분모를 전체 가중치 합(1.0)으로 고정하거나 동의 소스 수를 신뢰도에 반영한다. |
| 3 | Low | `signal_generation.py:421-429` | 내부 임계 0.3 이 하드코딩되어 `SignalGenerationConfig` 밖에 있다. 레포 방침(메모리 "No fixed constants")과도 어긋난다. | 설정 필드로 옮긴다(되살릴 경우). |
| 4 | Low | `signal_generation.py:293-306` | 미국 Polygon 분봉 기반이다. KRX 분봉은 `minute_bars`(KST naive)에서 읽어야 하며, 되살리면 데이터 소스를 바꿔야 한다. | 되살리지 않는다. |
| 5 | Low | `signal_generation.py:110`, `447-449` | `set_model` 호출자가 없어 ML 구성요소는 항상 "No model loaded" 다. `use_ml=True` 기본값이 가중치만 차지한다. | 정리 시 함께 제거한다. |

## 테스트
이 모듈을 import 하는 테스트가 없다. `_combine_signals` 같은 순수 함수도 검증되지 않는다.

## 관련
- [`__init__.py`](__init__.py.md)
- `src/daytrade_it/domain/entities/signal.py`, `src/daytrade_it/domain/events/trading_events.py`
- `src/daytrade_it/application/signals/` (현행 신호 경로)
