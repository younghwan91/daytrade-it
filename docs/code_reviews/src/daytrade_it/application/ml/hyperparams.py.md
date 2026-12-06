# `src/daytrade_it/application/ml/hyperparams.py`

> 기준 커밋 `a5f240c` · 231줄 · 계층: application · 실매매 경로: 아니오

## 역할
XGBoost 하이퍼파라미터 기본값(`XGBoostParams`, `hyperparams.py:16-91`), Optuna 탐색 공간(`:95-105`), 시계열 CV 목적함수(`OptunaObjective`, `:108-192`),
스터디 생성 헬퍼(`create_study`, `:195-231`)를 둔다. gpt-quant-v2 유래이며 호출자는 같은 패키지의 `trainer.py:26-31,235,270-283,425` 뿐이다.
`trainer.py` 자체가 런타임 호출자가 없으므로 이 파일도 미사용이다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `XGBoostParams` | dataclass | 14개 필드, `to_dict()`, `from_dict(params)` | 기본 파라미터(`multi:softprob`, `n_jobs=-1`) |
| `DEFAULT_PARAM_SPACE` | 상수 | `dict[str, dict]` | 9개 파라미터 범위 |
| `OptunaObjective` | dataclass(callable) | `(X, y, n_splits=5, param_space, scoring="f1_weighted")`, `__call__(trial) -> float` | `TimeSeriesSplit` CV 평균 점수 |
| `create_study` | 함수 | `(study_name, direction, storage, load_if_exists, sampler, pruner) -> Study` | TPE(seed 42) + MedianPruner |

## 데이터 흐름
- **입력**: `trainer.py:270-276` 이 스케일된 `X`(ndarray)·`y`(0/1/2 라벨)를 넘긴다.
- **처리**: `__call__`(`:129`) → `_sample_params`(`:161-192`) → `XGBClassifier(**params, ...)`(`:140-147`) → `cross_val_score(cv=TimeSeriesSplit)`(`:149-157`) → 평균.
- **출력/부작용**: 점수 float. `create_study` 는 `storage` 가 주어지면 Optuna DB 에 기록한다(`:222-229`).
- **외부 의존**: `optuna`, `sklearn.model_selection`, `xgboost`.

## 상태·동시성
`OptunaObjective` 는 `X`·`y` 참조를 보유한다. 병렬성: XGBoost `n_jobs=-1`(`:145`)과 `cross_val_score(n_jobs=-1)`(`:156`)가 중첩된다.

## 에러 처리
없음. 알 수 없는 `type` 의 탐색 공간 항목은 조용히 건너뛴다(`:175-190`, else 분기 없음).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:145`, `:156` | XGBoost `n_jobs=-1` 과 `cross_val_score(n_jobs=-1)` 이 중첩돼 코어 수의 제곱만큼 스레드를 띄운다. simnode 공유 자원 규칙(CLAUDE.md "numpy 를 여러 프로세스로 돌릴 땐 …=1")과 충돌한다. | 바깥(CV)만 병렬로 두고 모델은 `n_jobs=1` 로 고정한다. |
| 2 | Medium | `:149` | `TimeSeriesSplit` 에 `gap` 이 없다. 라벨이 미래 구간 수익률이면 학습 끝과 검증 시작이 겹쳐 누수가 생긴다(레포 연구 오류 유형). | 라벨 지평만큼 `gap` 을 두거나 purge/embargo 를 적용한다. |
| 3 | Low | `:146` | `use_label_encoder=False` 는 xgboost 2.x 에서 제거된 인자다(`pyproject.toml:35` `xgboost>=2.0.0`). 경고만 나고 무시되는 것으로 보인다(미확인). | 인자를 지운다. |
| 4 | Low | `:220` | `MedianPruner` 를 기본으로 걸지만 목적함수가 `trial.report` 를 부르지 않아 가지치기가 절대 일어나지 않는다. | `NopPruner` 로 바꾸거나 fold 별로 `report`/`should_prune` 을 부른다. |
| 5 | Low | `:46`, `:64` | `scale_pos_weight` 는 이진 분류 전용인데 `multi:softprob` 와 같이 넘긴다. 효과 없는 파라미터가 메타데이터에 남는다. | 다중 분류에서는 `sample_weight` 로 대체하고 이 필드는 뺀다. |
| 6 | Low | `:126` | `DEFAULT_PARAM_SPACE.copy()` 는 얕은 복사라 내부 dict 를 바꾸면 전역 기본값이 오염된다. | `copy.deepcopy` 를 쓴다. |

## 테스트
이 파일을 import 하는 테스트는 없다(`tests/` 검색 결과 0건). `_sample_params` 의 타입 분기, `from_dict` 필터링, CV 점수 모두 미검증이다.

## 관련
- [trainer.py](trainer.py.md)
- [../../../../../../docs/research/README.md](../../../../../../docs/research/README.md) — 연구 오류 유형·누수 사례
