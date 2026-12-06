# `src/daytrade_it/interfaces/api/routers/models.py`

> 기준 커밋 `a5f240c` · 395줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
ML 모델 레지스트리 조회·예측·단계 승격 REST 라우터다. gpt-quant-v2 레거시로, 앱에 등록되지 않는다 — `main._register_routers` 는 news·portfolio·signals·trades 만 포함한다(`src/daytrade_it/interfaces/api/main.py:364-369`). 또한 이 라우터가 읽는 `app.state.model_registry`·`app.state.model_predictor` 를 설정하는 코드가 레포 어디에도 없다(Grep: 이 파일 외 0건). 따라서 도달 불가능한 죽은 코드다. 임포트만 `routers/__init__.py:17` 에서 일어난다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | (`models.py:16`) | 미등록 |
| `ModelInfoResponse`, `ModelVersionResponse`, `PredictionRequest`(6자 ticker), `BatchPredictionRequest`(1~100개), `PredictionResponse`, `BatchPredictionResponse`, `PromoteModelRequest`(`development\|staging\|production`), `PromoteModelResponse` | pydantic class | (`models.py:24-101`) | 요청/응답 스키마 |
| `list_models` | GET `""` | `(request, current_user, name=None) -> list[ModelInfoResponse]` (`models.py:136-173`) | `registry.list_models(name)` |
| `list_model_versions` | GET `/{name}/versions` | `-> list[ModelVersionResponse]` (`models.py:176-214`) | 없으면 404 |
| `predict` | POST `/{name}/predict` | `(name, PredictionRequest, version=None) -> PredictionResponse` (`models.py:217-270`) | `predictor.load_model` → `predict(ticker)` |
| `predict_batch` | POST `/{name}/predict/batch` | `-> BatchPredictionResponse` (`models.py:273-336`) | `predict_batch(tickers)` |
| `promote_model` | PUT `/{name}/versions/{version}/promote` | `-> PromoteModelResponse` (`models.py:339-395`) | `registry.promote_model(name, version, stage)` |
| `_get_registry`, `_get_predictor` | 내부 함수 | `(request) -> Any` (`models.py:109-128`) | `app.state` 에 없으면 503 |

## 데이터 흐름
- **입력**: 없음(미등록). 의도상 HTTP 요청 → `app.state.model_registry`(`application/ml/registry.py:184` 의 `list_models` 와 이름이 맞는 객체로 추정, (미확인)).
- **처리**: 레지스트리·예측기 메서드 호출 결과를 응답 스키마로 옮긴다.
- **출력/부작용**: `promote_model` 은 레지스트리 상태를 바꾼다(의도상).
- **외부 의존**: `fastapi`, `pydantic`, `interfaces.api.dependencies`.

## 상태·동시성
없음(상태는 `app.state` 의 외부 객체).

## 에러 처리
`KeyError`→404, `ValueError`→400(승격), 예측 중 모든 예외→500 에 원본 메시지 포함(`models.py:256-260`, `312-316`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `models.py:16`, `src/daytrade_it/interfaces/api/main.py:364-369` | 라우터가 등록되지 않고 의존하는 `app.state.model_registry`/`model_predictor` 도 설정되지 않는다. 395줄이 도달 불가능하다 | 지우거나, 필요하면 `lifespan` 에서 레지스트리를 만들고 등록한다 |
| 2 | Low | `models.py:57-61` | `BatchPredictionRequest.tickers` 항목에 6자리 KRX 형식 검사가 없다(단건 `PredictionRequest` 는 길이 6 검사, `models.py:47-51`) | `list[Annotated[str, Field(pattern=r"^\d{6}$")]]` |
| 3 | Low | `models.py:256-260`, `312-316` | 500 응답 `detail` 에 내부 예외 메시지를 그대로 노출한다 | 로그에만 남긴다 |
| 4 | Low | `models.py:249-255` | `predictor.load_model` 후 `predict` 하는 사이에 같은 예측기 인스턴스를 다른 요청이 다른 모델로 바꿀 수 있다(공유 가변 상태) — 배선 시 경쟁 조건 | 요청 범위로 모델을 로드하거나 이름·버전을 `predict` 인자로 넘긴다 |

## 테스트
없음(Grep `routers.models`/`/api/v1/models` in `tests/` → 0건).

## 관련
- [`../main.py`](../main.py.md) — 라우터 등록
- `../../../../../../../src/daytrade_it/application/ml/registry.py`, `../../../../../../../src/daytrade_it/application/ml/predictor.py`
