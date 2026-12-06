# `src/daytrade_it/application/ml/storage.py`

> 기준 커밋 `a5f240c` · 108줄 · 계층: application · 실매매 경로: 아니오

## 역할
모델 객체를 디스크에 저장·로드한다. XGBoost 는 네이티브 JSON, 그 밖은 joblib 피클로 쓴다(`storage.py:12-108`).
`registry.py:10,30,105,180` 만 쓴다. 레지스트리 자체가 런타임 호출자가 없어 미사용이다(gpt-quant-v2 유래).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ModelStorage.SUPPORTED_EXTENSIONS` | 클래스 상수 | `{".joblib", ".pkl", ".json"}` | 정의만 있고 어디서도 검사하지 않는다(`:18`) |
| `ModelStorage.save_model` | 메서드 | `(model, path) -> None` | 모듈명이 `xgboost` 로 시작하면 `.json`, 아니면 `.joblib`(`:20-42`) |
| `ModelStorage.load_model` | 메서드 | `(path) -> Any` | `.json` 이면 XGBoost, 아니면 joblib(`:44-69`) |

## 데이터 흐름
- **입력**: `registry.py:105`(`storage_path/<name>/<version>/model`), `registry.py:180`(확장자 붙인 경로).
- **처리**: `save_model` → `_is_xgboost_model`(`:71-74`) → `_save_xgboost_model`(`:76-80`) 또는 `_save_sklearn_model`(`:100-104`). 경로 확장자를 바꿔 저장한다(`:78`, `:102`).
  `load_model` → `_load_xgboost_model`(`:82-98`) 또는 `joblib.load`(`:106-108`).
- **출력/부작용**: 파일 생성(`model.json` 또는 `model.joblib`), 상위 디렉터리 생성(`:32`), 로그.
- **외부 의존**: `joblib`, `xgboost`(지연 import).

## 상태·동시성
없음(무상태).

## 에러 처리
저장·로드의 모든 예외를 `OSError` 로 감싸 재전파한다(`:40-42`, `:67-69`). 로드 전 파일 존재를 검사해 `FileNotFoundError`(`:59-60`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:35-36`, `:63-64`, `:87-89` | `XGBClassifier` 를 저장하면 JSON 으로 쓰고, 로드는 `xgb.Booster` 로 돌려준다. 저장한 타입과 다른 객체가 돌아와 `predict_proba` 가 없다. `predictor.py:185-196` 은 `predict` 분기로 가는데 `Booster.predict` 는 DataFrame 이 아니라 `DMatrix` 를 요구해 예외가 난다(미확인: xgboost 버전별 동작). 레지스트리 왕복이 사실상 깨져 있다. | sklearn 래퍼는 `XGBClassifier().load_model` 로 복원하거나 저장 시 래퍼 타입을 메타데이터에 남긴다. |
| 2 | Low | `:90-98` | `except ImportError` 분기에서 같은 `import xgboost` 를 다시 시도한다. 첫 import 가 실패했다면 두 번째도 반드시 실패해 `joblib.load(json)` 으로 떨어지고, 그것도 실패한다. 분기 전체가 죽은 코드다. | 분기를 지우고 `ImportError` 를 그대로 올린다. |
| 3 | Low | `:106-108` | joblib(피클) 로드는 파일 내용으로 임의 코드를 실행한다. 경로가 `registry.json` 에서 오므로(`registry.py:176-180`) 그 파일을 쓸 수 있으면 코드 실행이 가능하다. | 신뢰 경계를 문서화하거나 XGBoost 네이티브 형식만 허용한다. |
| 4 | Low | `:18` | `SUPPORTED_EXTENSIONS` 가 어디서도 쓰이지 않는다. | 지우거나 `load_model` 에서 검사한다. |

## 테스트
이 파일을 import 하는 테스트는 없다. XGBoost 저장→로드 왕복 타입 보존이 검증되지 않는다.

## 관련
- [registry.py](registry.py.md), [predictor.py](predictor.py.md)
