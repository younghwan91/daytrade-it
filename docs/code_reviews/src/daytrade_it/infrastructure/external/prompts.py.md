# `src/daytrade_it/infrastructure/external/prompts.py`

> 기준 커밋 `a5f240c` · 121줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
레거시 `OpenAIClient` 의 영어 감성 분석 프롬프트와 function-calling JSON 스키마를 담는다(`prompts.py:1`, `:3-44`, `:80-113`). 미국 시스템 gpt-quant-v2 유래다. 실매매 뉴스 판정 프롬프트(v2, 한국어 고정 스키마)는 이 파일이 아니라 `anthropic_client.py:217-247` 에 있다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SENTIMENT_SYSTEM_PROMPT` | 상수 | `str` | 영어 system 지시문(`:3-14`) |
| `SENTIMENT_USER_PROMPT_TEMPLATE` | 상수 | `str.format` 템플릿 | 제목·출처·시각·본문·티커 + 출력 형식(`:16-44`) |
| `format_sentiment_user_prompt` | 함수 | `(title, content, source, published_at, tickers=None) -> str` | 템플릿 채우기(`:47-76`) |
| `SENTIMENT_ANALYSIS_SCHEMA` | 상수 | dict | `strict: True` function 스키마(`:80-113`) |

## 데이터 흐름
- **입력**: `openai_client.py:21-25`(유일한 사용처), 패키지 `__init__.py:37-42` 재수출. 테스트 없음.
- **처리**: `str.format` 으로 값 삽입(`:70-76`). 기사 본문은 값으로만 들어가므로 본문의 중괄호가 템플릿을 깨지 않는다.
- **출력/부작용**: 문자열·dict. 부작용 없음.
- **외부 의존**: 없음.

## 상태·동시성
없음.

## 에러 처리
없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:8-11`, `:39-42` | "actionable market signals", "catalysts that could move stock prices" 등 시세 판단을 LLM 에 맡기는 문구다. 현행 v2 설계는 판단을 코드에 두고 LLM 은 사실만 채운다(`anthropic_client.py:3-21`; 직접 "어떻게 움직일까" 프롬프트 v3 가 더 나빴다 `:20-21`). 레거시 전용이라 영향은 없다. | `openai_client.py` 와 함께 제거하거나 레거시로 표시한다. |
| 2 | Low | `:40-42` | 라벨 문턱 ±0.2 가 현행 `SIGNAL_THRESHOLD = 0.15`(`anthropic_client.py:95`)와 다르다. 다른 시스템이라 직접 충돌은 없지만 혼동 소지가 있다. | 제거 시 함께 정리한다. |

## 테스트
없음(Grep `SENTIMENT_SYSTEM_PROMPT`, `format_sentiment_user_prompt` in `tests/`: 0건).

## 관련
- `./openai_client.py.md`, `./anthropic_client.py.md`
