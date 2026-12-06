# `src/daytrade_it/application/ml/__init__.py`

> 기준 커밋 `a5f240c` · 67줄 · 계층: application · 실매매 경로: 아니오

## 역할
`application/ml` 패키지의 공개 이름을 한곳에서 다시 내보내는 파사드다(`__init__.py:7-36`, `__all__` `__init__.py:38-67`).
패키지 전체가 미국 시스템 gpt-quant-v2 의 XGBoost 파이프라인 유래다(`git log` 첫 커밋 `70b0f6e feat: complete gpt_quant_v2 trading system`).
`src`·`scripts` 어디에서도 `daytrade_it.application.ml` 패키지 루트를 import 하지 않는다. 유일한 외부 참조는
`application/handlers/signal_generation.py:27` 의 `TYPE_CHECKING` 전용 import(`ml.feature_engineer`)와
`tests/unit/application/ml/test_feature_engineer.py:11` 이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DEFAULT_KEYWORDS`, `MARKET_OPEN`, `MARKET_CLOSE`, `FeatureEngineer`, `NewsArticleProtocol`, `PriceBar`, `SentimentAnalysisProtocol` | 재수출 | — | `feature_engineer.py` |
| `DEFAULT_PARAM_SPACE`, `OptunaObjective`, `XGBoostParams`, `create_study` | 재수출 | — | `hyperparams.py` |
| `MLflowTracker` | 재수출 | — | `mlflow_tracker.py` |
| `ModelInfo`, `ModelRegistry`, `ModelStorage` | 재수출 | — | `model_info.py`·`registry.py`·`storage.py` |
| `LABEL_NAMES`, `ModelTrainer`, `SignalLabel`, `TrainedModel` | 재수출 | — | `trainer.py` |
| `ModelPredictor`, `PredictionDirection`, `PredictionResult` | 재수출 | — | `predictor.py`·`prediction.py` |

## 데이터 흐름
- **입력**: 없음(재수출만).
- **처리**: import 시 하위 모듈 전부를 즉시 로드한다(`__init__.py:7-36`). `hyperparams.py:10-13` 이 `optuna`·`xgboost`·`sklearn`,
  `mlflow_tracker.py:13-15` 가 `mlflow` 를 모듈 최상단에서 import 하므로 패키지 루트를 import 하면 이 무거운 의존성이 모두 로드된다.
- **출력/부작용**: 없음. 단, 하위 모듈 import 부작용(로깅 설정 없음)만 있다.
- **외부 의존**: `xgboost`·`scikit-learn`·`mlflow`·`optuna`(`pyproject.toml:35-40`), `joblib`, `numpy`, `pandas`.

## 상태·동시성
없음.

## 에러 처리
없음. 선택 의존성이 빠지면 패키지 import 자체가 `ImportError` 로 실패한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `__init__.py:16-30` | 하위 모듈 하나(예: `feature_engineer`)만 필요해도 `application.ml.feature_engineer` import 가 패키지 `__init__` 를 먼저 실행해 `mlflow`·`optuna`·`xgboost` 를 모두 로드한다. 테스트·타입체크 비용이 늘고 의존성 하나가 깨지면 `FeatureEngineer` 도 못 쓴다. | 패키지가 미사용이므로 정리 대상 여부를 먼저 결정한다. 유지한다면 `__init__` 를 비우거나 지연 import 로 바꾼다. |
| 2 | Low | 패키지 전체 | 런타임 호출자가 없다(위 "역할" 근거). 실매매·연구 경로 어디에도 쓰이지 않는 gpt-quant-v2 잔재다. | `README.md` "What's real vs. still a stub" 에 미사용으로 명시하거나 제거를 검토한다. |

## 테스트
패키지 루트를 직접 다루는 테스트는 없다. `tests/unit/application/ml/test_feature_engineer.py` 가 하위 모듈 import 를 통해 간접적으로 이 파일을 실행한다.

## 관련
- [feature_engineer.py](feature_engineer.py.md), [trainer.py](trainer.py.md), [predictor.py](predictor.py.md), [registry.py](registry.py.md)
- [../../../../../../src/daytrade_it/application/handlers/signal_generation.py](../../../../../../src/daytrade_it/application/handlers/signal_generation.py)
