# `src/daytrade_it/application/ml/registry.py`

> 기준 커밋 `a5f240c` · 300줄 · 계층: application · 실매매 경로: 아니오

## 역할
파일 기반 모델 레지스트리다. `storage_path/registry.json` 에 이름→버전→`ModelInfo` 를 저장하고, 아티팩트는 `storage_path/<name>/<version>/model.*` 에 둔다
(`registry.py:15-300`). 선택적으로 MLflow 에도 기록한다. `predictor.py:18,37` 과 `interfaces/api/routers/models.py:109-117`(`app.state.model_registry`)이
소비자로 설계돼 있으나 `app.state.model_registry` 를 설정하는 코드가 `src` 에 없다(검색 0건). 미사용 gpt-quant-v2 잔재다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ModelRegistry` | 클래스 | `(storage_path, mlflow_tracking_uri=None)` | 디렉터리 생성·`registry.json` 로드(`:20-35`) |
| `register_model` | 메서드 | `(model, name, version, metrics, parameters=None) -> ModelInfo` | 중복 버전 거부, 저장·기록(`:75-126`) |
| `get_model` | 메서드 | `(name, version=None) -> Any` | 아티팩트 로드(`:149-172`) |
| `list_models` | 메서드 | `(name=None) -> list[ModelInfo]` | `:184-201` |
| `get_latest_version` | 메서드 | `(name) -> str` | `created_at` 최댓값(`:203-220`) |
| `promote_model` | 메서드 | `(name, version, stage)` | 단계 변경·저장·MLflow 전이(`:222-250`) |
| `delete_model` | 메서드 | `(name, version)` | 아티팩트 디렉터리 `rmtree`·항목 삭제(`:272-300`) |

## 데이터 흐름
- **입력**: 호출자 없음. 모델 객체, 이름·버전 문자열, 지표 dict.
- **처리**: `register_model` → `ModelStorage.save_model`(`:105`) → `ModelInfo`(`:107-115`) → `_save_registry`(`:66-73`) → `_log_to_mlflow`(`:128-147`).
  `get_model` → `_load_model_artifact`(`:174-182`, `.joblib`→`.json`→`.pkl` 순 탐색).
- **출력/부작용**: `registry.json` 덮어쓰기, 아티팩트 파일, `shutil.rmtree`(`:293`), MLflow 런 생성(`:133`)과 전역 tracking URI 변경(`:42`), 로그.
- **외부 의존**: `json`, `mlflow`(지연 import), `storage.py`, `model_info.py`.

## 상태·동시성
`_registry` 메모리 사본(`:32`)을 매 변경마다 파일 전체로 다시 쓴다. 프로세스 간 락이 없어 두 프로세스가 동시에 등록하면 나중 쓰기가 앞 항목을 지운다.

## 에러 처리
- `_load_registry` 는 모든 예외를 삼키고 빈 레지스트리를 돌려준다(`:62-64`).
- MLflow 기록·단계 전이 실패는 경고 로그만 남긴다(`:146-147`, `:269-270`). `mlflow.sklearn.log_model` 실패는 `pass` 로 완전히 삼킨다(`:140-145`).
- 미존재 이름·버전은 `KeyError`, 잘못된 단계는 `ValueError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:62-64`, `:66-73` | `registry.json` 이 손상돼 로드에 실패하면 빈 레지스트리로 시작하고, 다음 `register_model`/`promote_model` 이 그 빈 상태로 파일을 덮어써 기존 항목 전부를 잃는다. 쓰기도 원자적이지 않다(`open(..., "w")`). | 로드 실패는 예외로 올리고, 쓰기는 임시 파일 + `os.replace` 로 한다. |
| 2 | Medium | `:288-293` | `delete_model` 이 `registry.json` 에 적힌 `artifact_path.parent` 를 검증 없이 `rmtree` 한다. `artifact_path` 가 빈 값이면 `Path('.').parent` 는 `.` 이라 현재 작업 디렉터리를 지운다(`model_info.py:19,51` 기본값 `Path()`). 이름·버전에 `..` 가 들어가도 `storage_path` 밖을 지울 수 있다(`:101`). | 삭제 대상이 `storage_path` 하위인지 `resolve().is_relative_to` 로 확인하고, 이름·버전 문자를 제한한다. |
| 3 | Low | `:128-147`, `:252-270` | MLflow 기록 시 `registered_model_name` 을 넘기지 않아 MLflow 모델 레지스트리에 모델이 등록되지 않는다. 그 결과 `_update_mlflow_stage` 의 `transition_model_version_stage` 는 항상 실패하고 경고로 삼켜진다. 또 MLflow 버전 번호(정수)와 이 레지스트리의 버전 문자열이 다르다. 단계 전이 API 는 MLflow 2.9+ 에서 폐기 예정이다(미확인). | MLflow 를 쓰려면 등록까지 하고 alias 를 쓰거나, MLflow 연동을 제거한다. |
| 4 | Low | `:110`, `:219` | 최신 버전을 시간대 없는 `datetime.now()` 의 `created_at` 으로 고른다. 같은 초에 두 버전이 등록되거나 호스트 시계가 바뀌면 순서가 뒤집힌다. | 단조 증가 버전 번호나 aware 시각을 쓴다. |
| 5 | Low | `:105-120` | 저장 후 `registry.json` 쓰기가 실패하면 아티팩트만 남고 항목은 없다. | 기록 실패 시 아티팩트를 정리한다. |

## 테스트
이 파일을 import 하는 테스트는 없다. 손상 파일 복구, 삭제 경로 검증, 동시 등록, 왕복 로드(`storage.py` #1) 모두 미검증이다.

## 관련
- [storage.py](storage.py.md), [model_info.py](model_info.py.md), [predictor.py](predictor.py.md), [mlflow_tracker.py](mlflow_tracker.py.md)
- [../../../../../../src/daytrade_it/interfaces/api/routers/models.py](../../../../../../src/daytrade_it/interfaces/api/routers/models.py)
