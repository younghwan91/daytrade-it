# `src/daytrade_it/domain/value_objects/sentiment.py`

> 기준 커밋 `a5f240c` · 141줄 · 계층: domain · 실매매 경로: 예

## 역할
감성 점수(−1~1)·라벨(BULLISH/BEARISH/NEUTRAL)·확신도(0~1) 값 객체다(`sentiment.py:11-141`).
라이브 판정기 `infrastructure/external/anthropic_client.py:136-152`(`to_sentiment`)가 LLM 판정을 이 타입으로 바꾸고(`score > 0.15` 면 BULLISH),
`application/signals/news_entry.py:70-73` 이 BULLISH 만 진입 후보로 넘기며, `signal_generator.py:75-153` 이 신호로 바꾼다.
`RiskGate.evaluate` 는 이 타입을 `SentimentLike` 로 구조적으로 받는다(`domain/services/risk_gate.py:9-11`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SentimentLabel` | StrEnum | `BULLISH, BEARISH, NEUTRAL` | `:11-16` |
| `Sentiment` | ValueObject | `score ∈ [−1,1], label, confidence ∈ [0,1]` | `:19-30` |
| `coerce_label` | field_validator(before) | 대소문자 무시 문자열 → enum | `:40-52` |
| `validate_score_label_consistency` | model_validator | BULLISH 는 score ≥ 0, BEARISH 는 score ≤ 0 | `:62-70` |
| `bullish` / `bearish` / `neutral` | classmethod | 팩토리 | `:72-104` |
| `is_bullish` / `is_bearish` / `is_neutral` | property | — | `:106-119` |

## 데이터 흐름
- **입력**: `anthropic_client.py:152`, `openai_client.py:69`, ORM `infrastructure/persistence/models.py:86`.
- **처리**: 점수·확신도 범위 → 라벨 변환 → 일관성 검사.
- **출력/부작용**: 없음.
- **외부 의존**: `pydantic`.

## 상태·동시성
불변.

## 에러 처리
범위·라벨·일관성 위반 시 `ValueError` → `ValidationError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:62-70` | 일관성 검사가 느슨하다: BULLISH·BEARISH 에 score 0 을 허용하고, NEUTRAL 에는 어떤 점수(예: 0.9)도 허용한다. BULLISH·score 0 은 `signal_generator.py:131-133` 에서 `risk_reward_ratio=0` → `ValidationError` 로 이어진다(signal_generator 문서 #3). 라이브는 라벨을 점수 문턱으로 정하므로(`anthropic_client.py:146-151`) 도달하지 않는다. | BULLISH 는 `score > 0`, BEARISH 는 `score < 0` 으로 좁히거나, 생성 쪽에서 0 을 처리한다. |
| 2 | Low | `:30` | `confidence` 가 `Confidence` 값 객체가 아니라 float 이라 검증이 중복 구현돼 있다(`:54-60` vs `confidence.py:19-25`). | `Confidence` 를 재사용한다(필드 타입 변경은 `SentimentLike` 호환성 확인 필요). |

## 테스트
`tests/unit/domain/test_value_objects.py:108-130`(`TestSentiment`: 범위, 라벨 변환, 일관성, 팩토리). 간접: `tests/unit/domain/test_risk_gate.py`, `tests/unit/application/signals/test_news_entry.py`.

## 관련
- [base.py](base.py.md), [confidence.py](confidence.py.md), [../services/signal_generator.py](../services/signal_generator.py.md), [../services/risk_gate.py](../services/risk_gate.py.md)
- [../../../../../../src/daytrade_it/infrastructure/external/anthropic_client.py](../../../../../../src/daytrade_it/infrastructure/external/anthropic_client.py)
