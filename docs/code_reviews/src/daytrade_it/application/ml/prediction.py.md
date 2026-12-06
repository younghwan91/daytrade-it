# `src/daytrade_it/application/ml/prediction.py`

> 기준 커밋 `a5f240c` · 99줄 · 계층: application · 실매매 경로: 아니오

## 역할
ML 예측 결과(방향·확신도·클래스 확률·사용 특성·모델 버전·시각)를 담는 dataclass 와 방향 enum 이다(`prediction.py:13-99`).
`predictor.py:17,92-104,248-260` 만 생성한다. `predictor.py` 가 런타임 호출자가 없어 이 파일도 미사용이다(gpt-quant-v2 유래).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `PredictionDirection` | StrEnum | `BUY`, `SELL`, `HOLD` | `:13-18` |
| `PredictionResult` | dataclass | `ticker, direction, confidence, probabilities, features_used, model_version, predicted_at=datetime.now` | `__post_init__` 검증(`:43-54`) |
| `PredictionResult.to_dict` / `from_dict` | 메서드 | dict 왕복 | `:56-90` |
| `PredictionResult.is_actionable` | property | `-> bool` | `direction != HOLD and confidence >= 0.6`(`:92-99`) |

## 데이터 흐름
- **입력**: `predictor.py:92-104`(정상), `predictor.py:248-260`(오류 시 HOLD).
- **처리**: 확신도 범위·필수 확률 키(`buy_prob`/`sell_prob`/`hold_prob`) 검증(`:45-51`), 문자열 방향을 enum 으로 변환(`:53-54`).
- **출력/부작용**: 없음.
- **외부 의존**: 표준 라이브러리만.

## 상태·동시성
가변 dataclass. 없음.

## 에러 처리
확신도 범위 밖·확률 키 누락 시 `ValueError`(`:45-51`). 알 수 없는 방향 문자열은 `PredictionDirection(...)` 의 `ValueError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:41` | `predicted_at` 기본값이 시간대 없는 `datetime.now`(호스트 로컬 시각)다. 레포의 다른 엔티티는 aware UTC(`domain/entities/base.py:27-28`)를 쓴다. | `datetime.now(UTC)` 또는 KST aware 로 통일한다. |
| 2 | Low | `:99` | 행동 가능 문턱 0.6 이 하드코딩돼 있다. 레포 방침(고정 상수 지양)과 어긋나고, 이 값이 평가된 근거가 없다. | 설정으로 빼거나 미사용 코드로 정리한다. |
| 3 | Low | `:45-51` | 확률 합(≈1)·각 확률 범위는 검증하지 않는다. 오류 결과(`predictor.py:248-260`)는 `confidence=0.0` 과 `hold_prob=1.0` 이 서로 모순이다. | 확률 범위 검증을 추가하고 오류 결과는 별도 필드로 표시한다. |

## 테스트
이 파일을 import 하는 테스트는 없다.

## 관련
- [predictor.py](predictor.py.md)
