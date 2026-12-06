# `src/daytrade_it/application/ml/predictor.py`

> 기준 커밋 `a5f240c` · 260줄 · 계층: application · 실매매 경로: 아니오

## 역할
레지스트리에서 모델을 로드해 종목별 BUY/SELL/HOLD 예측을 내는 서빙 클래스다(`predictor.py:23-260`).
특성 준비(`_prepare_features`, `:140-174`)는 종목과 무관한 고정 자리표시값이다(docstring `:143-144` 가 스스로 "In a real implementation…"이라 적는다).
`interfaces/api/routers/models.py:119-128` 이 `app.state.model_predictor` 를 기대하지만 그 상태를 설정하는 코드가 `src` 에 없다(검색 0건).
따라서 미사용 gpt-quant-v2 잔재다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ModelPredictor` | dataclass | `(registry: ModelRegistry, feature_engineer: FeatureEngineer)` | `:23-40` |
| `load_model` | 메서드 | `(name, version=None) -> ModelInfo` | 최신 또는 지정 버전 로드(`:42-69`) |
| `predict` | 메서드 | `(ticker) -> PredictionResult` | 단일 예측(`:71-104`) |
| `predict_batch` | 메서드 | `(tickers) -> list[PredictionResult]` | 실패 시 HOLD 결과로 대체(`:106-130`) |
| `get_loaded_model_info` | 메서드 | `() -> ModelInfo \| None` | `:132-138` |

## 데이터 흐름
- **입력**: 호출자 없음(위 근거). `ticker` 문자열.
- **처리**: `predict` → `_prepare_features`(`:140-174`, 고정값 + `datetime.now()` 의 시·요일) → `_get_probabilities`(`:176-198`) → `_determine_direction`(`:200-215`, argmax)
  → `_calculate_confidence`(`:217-236`) → `PredictionResult`.
- **출력/부작용**: `PredictionResult`. `_model`·`_model_info` 인스턴스 상태 갱신. 로그.
- **외부 의존**: `numpy`, `pandas`, `registry.py`, `feature_engineer.py`(비공개 멤버 `_get_default_price_features`·`_is_fitted` 직접 접근, `:152`, `:170`).

## 상태·동시성
`_model`·`_model_info` 가변 상태. 로드 중 예측이 겹치면 다른 모델 정보가 섞일 수 있다(락 없음).

## 에러 처리
모델 미로드 시 `RuntimeError`(`:83-84`). `predict_batch` 는 모든 예외를 잡아 로그 후 HOLD·confidence 0 결과로 바꾼다(`:123-128`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `:97-99`, `:209-215`, `trainer.py:34-39` | 클래스 인덱스 해석이 학습 쪽과 반대다. 학습은 `SELL=0, HOLD=1, BUY=2`(`trainer.py:37-39`)로 라벨링하는데 여기서는 인덱스 0=BUY, 1=SELL, 2=HOLD 로 읽는다. `ModelTrainer` 로 만든 모델을 이 예측기에 걸면 SELL 예측이 BUY 로, BUY 예측이 HOLD 로 나간다. 같은 레포의 `signal_generation.py:360-362` 는 `SELL(0)/HOLD(1)/BUY(2)` 로 읽어 두 소비자가 서로 다르다. 현재 미사용이라 실손실은 없다. | 라벨 매핑을 `trainer.LABEL_NAMES` 하나에서 가져오고, 모델의 `classes_` 로 인덱스를 확인한다. 왕복 테스트를 추가한다. |
| 2 | Medium | `:140-174` | 특성이 종목과 무관한 상수(+현재 시·요일)다. 어느 종목이든 같은 시각이면 같은 예측이 나온다. API 라우터(`interfaces/api/routers/models.py`)가 이 객체를 서빙하도록 설계돼 있어, 연결되면 의미 없는 예측이 실제 값처럼 노출된다. | 연결 전까지 `NotImplementedError` 를 내거나 결과에 `is_placeholder` 를 표시한다(`interfaces/mcp/tools.py:1529-1531` 의 학습 도구가 같은 방식을 쓴다). |
| 3 | Medium | `:185-196` | 확률 길이가 2 이면 `[p0, p1, 0]` 을 BUY/SELL 로 해석한다(`:189-190`). 이진 모델의 0/1 의미와 무관한 임의 매핑이다. `predict_proba` 가 없고 `predict` 가 확률 벡터(Booster `multi:softprob`)를 돌려주면 `isinstance(int)` 가 거짓이라 전부 0 → argmax 0 → BUY·confidence 0.0 이 된다(`:192-196`). | 지원하지 않는 모델 형태는 예외로 거절한다. `storage.py` 왕복 문제(#1)와 함께 고친다. |
| 4 | Low | `:103`, `:159-160`, `:259` | 시간대 없는 `datetime.now()` 를 쓴다. 특성의 `hour_of_day` 가 호스트 시간대에 따라 바뀐다. | KST aware 로 통일한다. |
| 5 | Low | `:198` | 모델이 아무 메서드도 없으면 균등 확률을 돌려 HOLD 로 조용히 통과한다. | 예외로 바꾼다. |

## 테스트
이 파일을 import 하는 테스트는 없다. 라벨 순서 왕복(학습→예측), 이진 모델, Booster 로드 경로가 모두 미검증이다.

## 관련
- [trainer.py](trainer.py.md), [registry.py](registry.py.md), [storage.py](storage.py.md), [prediction.py](prediction.py.md)
- [../../../../../../src/daytrade_it/interfaces/api/routers/models.py](../../../../../../src/daytrade_it/interfaces/api/routers/models.py)
- [../../../../../../src/daytrade_it/application/handlers/signal_generation.py](../../../../../../src/daytrade_it/application/handlers/signal_generation.py)
