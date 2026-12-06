# `src/daytrade_it/application/ml/trainer.py`

> 기준 커밋 `a5f240c` · 484줄 · 계층: application · 실매매 경로: 아니오

## 역할
3클래스(SELL/HOLD/BUY) XGBoost 분류기를 학습·평가·저장한다(`trainer.py:34-484`). Optuna 최적화(`hyperparams.py`)와 시계열 CV 평가를 포함한다.
`interfaces/mcp/tools.py:1525-1556` 의 `train_model` 도구는 `ctx.model_trainer` 존재만 확인하고 하드코딩 지표(`is_placeholder=True`)를 돌려줄 뿐 이 클래스를 부르지 않는다.
`src`·`scripts` 에서 `ModelTrainer` 를 생성하는 곳이 없다(검색 0건). 미사용 gpt-quant-v2 잔재다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SignalLabel` | IntEnum | `SELL=0, HOLD=1, BUY=2` | `:34-39` |
| `LABEL_NAMES` | 상수 | `dict[int,str]` | `:43-47` |
| `TrainedModel` | dataclass | `model, feature_engineer, params, metrics, feature_names, label_names, created_at, model_version` | 예측·저장·로드(`:50-174`) |
| `TrainedModel.predict` / `predict_proba` / `predict_label` | 메서드 | `(DataFrame) -> ndarray / list[str]` | 열 순서 맞춘 뒤 예측(`:74-111`) |
| `TrainedModel.save` / `load` | 메서드 | `(path)` | `model.ubj` + joblib 메타·FeatureEngineer(`:113-163`) |
| `ModelTrainer` | dataclass | `(feature_engineer, model_dir, n_cv_splits=5, optimization_trials=50)` | `:177-199` |
| `ModelTrainer.train` | 메서드 | `(training_data, params=None, target_column="label", optimize_hyperparams=True) -> TrainedModel` | `:201-249` |
| `ModelTrainer.train_with_validation` | 메서드 | `(train_data, val_data, params, target_column, early_stopping_rounds=20) -> TrainedModel` | `:392-458` |
| `ModelTrainer.save_model` / `load_model` | 메서드 | `(trained_model, model_name)` / `(model_name)` | `:460-484` |

## 데이터 흐름
- **입력**: 호출자 없음. `label` 열을 포함한 시간순 DataFrame 을 가정한다(시간순 정렬은 검증하지 않는다).
- **처리**: `train` → `FeatureEngineer.fit_scaler`·`transform`(`:227-228`) → `_optimize_hyperparams`(`:251-297`) → `_train_model`(`:299-317`)
  → `_evaluate_model`(`:319-390`, `TimeSeriesSplit` 재학습·예측 누적).
- **출력/부작용**: `TrainedModel`. `save` 는 `model_dir/<name>/` 에 `model.ubj`·`metadata.joblib`·`feature_engineer.joblib` 를 쓴다(`:119-134`). `__post_init__` 가 `model_dir` 를 만든다(`:198-199`). Optuna 진행 표시줄(`:283`).
- **외부 의존**: `xgboost`, `sklearn.metrics`, `sklearn.model_selection`, `joblib`, `optuna`(간접).

## 상태·동시성
`feature_engineer` 를 공유 참조로 받아 `fit_scaler` 로 상태를 바꾼다(`:227`, `:419`). 같은 `FeatureEngineer` 로 두 번 학습하면 앞 `TrainedModel` 의 스케일러도 바뀐다(같은 객체).

## 에러 처리
`target_column` 이 없으면 `ValueError`(`:220-221`, `train` 만; `train_with_validation` 은 `KeyError`). 그 밖에는 예외를 잡지 않는다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | High | `:34-39` vs `predictor.py:97-99,209-215` | 이 파일의 라벨(SELL=0, HOLD=1, BUY=2)과 `ModelPredictor` 의 인덱스 해석(0=BUY, 1=SELL, 2=HOLD)이 다르다. 이 트레이너로 만든 모델을 예측기로 서빙하면 SELL→BUY 로 뒤집힌다. 현재 미사용이라 실손실은 없다. | 라벨 매핑을 한 곳(`LABEL_NAMES`)에서만 정의하고 예측기가 그것을 쓰게 한다. |
| 2 | Medium | `:227-241` | 스케일러를 전체 데이터에 fit 한 뒤(`:227`) 같은 데이터로 하이퍼파라미터를 고르고(`:233`) 같은 fold 로 평가한다(`:241`). 보고 지표가 선택 편향·전처리 누수로 낙관적이다. | 홀드아웃을 분리하고, 스케일링·결측 처리를 fold 안 파이프라인으로 옮긴다(`sklearn.pipeline.Pipeline`). |
| 3 | Medium | `:335` | `TimeSeriesSplit` 에 `gap`·purge 가 없다. 라벨이 미래 수익률 구간이면 경계 표본이 겹쳐 누수가 생긴다. | 라벨 지평만큼 `gap` 을 둔다. |
| 4 | Medium | `:432-450` | 조기 종료를 검증 세트로 하고 지표도 같은 검증 세트로 낸다. 지표가 낙관적이다. | 조기 종료용 세트와 평가용 세트를 분리한다. |
| 5 | Low | `:71`, `:279` | `datetime.utcnow` 는 Python 3.12 에서 폐기 예정이고 naive 값을 만든다. | `datetime.now(UTC)` 를 쓴다. |
| 6 | Low | `:293` | `use_label_encoder` 는 xgboost 2.x 에서 제거된 인자다(미확인: 경고 후 무시). | 지운다. |
| 7 | Low | `:428-431` | `params` 에 `early_stopping_rounds` 가 들어 있으면 키워드 중복으로 `TypeError` 가 난다. | `params` 에서 빼고 병합한다. |
| 8 | Low | `:152` | `feature_engineer.joblib` 를 피클로 로드한다. 신뢰하지 않는 디렉터리면 코드 실행이 가능하다. | 신뢰 경계를 문서화한다. |

## 테스트
이 파일을 import 하는 테스트는 없다(`tests/unit/interfaces/mcp/test_tools.py:213-217` 는 스텁 클래스를 쓴다). 라벨 매핑 왕복, CV 누수, 저장·로드 미검증.

## 관련
- [hyperparams.py](hyperparams.py.md), [feature_engineer.py](feature_engineer.py.md), [predictor.py](predictor.py.md)
- [../../../../../../src/daytrade_it/interfaces/mcp/tools.py](../../../../../../src/daytrade_it/interfaces/mcp/tools.py)
