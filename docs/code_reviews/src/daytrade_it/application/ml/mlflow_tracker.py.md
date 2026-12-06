# `src/daytrade_it/application/ml/mlflow_tracker.py`

> 기준 커밋 `a5f240c` · 265줄 · 계층: application · 실매매 경로: 아니오

## 역할
MLflow 실험 추적(런 시작·파라미터·지표·모델·아티팩트 기록)과 최고 런 조회를 감싼 dataclass 다(`mlflow_tracker.py:18-265`).
gpt-quant-v2 유래이며 `__init__.py:22` 재수출 외에 `src`·`scripts`·`tests` 어디에서도 쓰이지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MLflowTracker` | dataclass | `(tracking_uri="mlruns", artifact_location=None)` | 생성 시 전역 tracking URI 설정 |
| `start_run` | 메서드 | `(experiment_name, run_name=None, tags=None, nested=False) -> str` | 실험 get-or-create 후 런 시작(`:42-78`) |
| `log_params` / `log_metrics` / `log_artifact` / `log_dict` / `set_tags` | 메서드 | dict/경로 입력 | 활성 런 없으면 `RuntimeError` |
| `log_model` | 메서드 | `(model, model_name, registered_model_name, signature, input_example) -> str` | `mlflow.xgboost.log_model`(`:106-136`) |
| `end_run` | 메서드 | `(status="FINISHED")` | `:173-181` |
| `get_best_run` / `get_run` / `load_model` | 메서드 | — | 조회(`:183-232`) |
| `run_context` | contextmanager | `(experiment_name, run_name, tags) -> Iterator[str]` | 예외 시 FAILED 로 종료(`:239-265`) |

## 데이터 흐름
- **입력**: 호출자 없음.
- **처리**: `__post_init__`(`:37-40`)에서 `mlflow.set_tracking_uri` → `start_run`(`:61-78`) → `log_*` 는 `mlflow` 전역 활성 런에 기록.
- **출력/부작용**: 로컬 `mlruns/` 디렉터리 또는 원격 MLflow 서버에 기록. 전역 `mlflow` 상태(tracking URI·활성 런 스택)를 바꾼다.
- **외부 의존**: `mlflow`, `mlflow.xgboost` 플레이버.

## 상태·동시성
`_active_run_id`(`:35`)를 자체 보관하지만 실제 기록 대상은 `mlflow` 모듈 전역 활성 런이다. 두 상태가 어긋날 수 있다. 스레드 안전하지 않다.

## 에러 처리
활성 런이 없으면 `RuntimeError`(`:86-87` 등). `run_context` 는 예외 시 FAILED 로 닫고 재전파(`:258-265`). 재시도 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:39` | 인스턴스 생성만으로 프로세스 전역 `mlflow` tracking URI 를 바꾼다. 같은 프로세스의 `registry.py:42` 도 전역을 바꾸므로 나중 생성자가 이긴다. | `MlflowClient(tracking_uri)` 만 쓰고 전역 설정을 피한다. |
| 2 | Low | `:47-78`, `:173-181` | `nested=True` 로 자식 런을 열고 `end_run` 하면 `_active_run_id=None` 이 되어 부모 런이 열려 있어도 이후 `log_*` 가 `RuntimeError` 를 낸다. | 런 ID 스택을 유지하거나 `mlflow.active_run()` 을 기준으로 판단한다. |
| 3 | Low | `:129-135` | `artifact_path=` 는 MLflow 3 에서 `name=` 으로 바뀐 인자다(미확인, `pyproject.toml:39` 는 `mlflow>=2.10.0` 로 상한 없음). | 버전 상한을 두거나 새 인자명을 쓴다. |
| 4 | Low | 파일 전체 | 런타임 호출자 0건. | 패키지 정리 시 함께 제거를 검토한다. |

## 테스트
이 파일을 import 하는 테스트는 없다. 전 메서드 미검증.

## 관련
- [registry.py](registry.py.md), [trainer.py](trainer.py.md)
