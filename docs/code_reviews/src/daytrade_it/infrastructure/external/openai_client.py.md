# `src/daytrade_it/infrastructure/external/openai_client.py`

> 기준 커밋 `a5f240c` · 544줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
OpenAI Chat Completions(function calling)로 영어 뉴스 감성(`BULLISH/BEARISH/NEUTRAL`, 점수·확신도)을 받는 클라이언트다(`openai_client.py:1`, `:115-125`, `:398-535`). 미국 시스템 gpt-quant-v2 유래 레거시다: 기본 모델 `gpt-4o-mini`(`:91`), 2024년 가격표(`:35-42`), 영어 프롬프트(`prompts.py`). 실제 뉴스 판정은 `anthropic_client.py`(Haiku 5.5)가 하고, 이 클라이언트는 MCP 도구와 CQRS 핸들러에서만 참조된다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TOKEN_PRICING`, `CHARS_PER_TOKEN` | 상수 | | 2024년 단가, 글자/토큰 4(`:35-45`) |
| `SentimentAnalysis` | Pydantic | score[-1,1], label, confidence[0,1], key_points, reasoning; `to_sentiment()` | 응답 모델(`:48-73`) |
| `UsageStats` | dataclass | 토큰·추정 비용 | `:76-83` |
| `OpenAIClientConfig` | dataclass | api_key, model, temperature=0.1, max_tokens=1024, timeout=60.0, max_retries=3, base_url | `:86-96` |
| `RateLimitState` | dataclass | 남은 요청·토큰 | `:99-112` |
| `OpenAIClient` | 클래스 | `(config=None, settings=None)`; `async analyze_sentiment(article) -> SentimentAnalysis`; `estimate_tokens`, `estimate_cost`, `close` | `:115-535` |

## 데이터 흐름
- **입력**: `src/daytrade_it/interfaces/mcp/tools.py:421`(DI 컨테이너 해석), `:575`(`analyze_sentiment`), `src/daytrade_it/interfaces/mcp/mcp_server.py:557-564`(키가 주어지면 생성), `src/daytrade_it/application/handlers/news_analysis.py:37`(TYPE_CHECKING 임포트), `:222`(`analyze_sentiment`). 키: `settings.openai.api_key`(env 접두 `GPTQ_OPENAI_`, `shared/config/settings.py:169-182`).
- **처리**: `analyze_sentiment`(`:398`) → `format_sentiment_user_prompt`(`:415-421`) → system+user 메시지(`:423-426`) + `tools`/`tool_choice` 강제(`:429-434`, `:334-339`) → `_make_request`(`:307-396`: POST `/chat/completions`, 헤더로 속도 제한 상태 갱신 `:350`) → 사용량 누적(`:461-462`) → `tool_calls[0].function.arguments` 또는 `content` 를 JSON 파싱(`:477-488`) → `SentimentAnalysis(**arguments)`(`:491`).
- **출력/부작용**: `SentimentAnalysis`. 인스턴스 누적 사용량·속도 제한 상태 갱신. info/debug 로그(제목 앞 50자 `:443`).
- **외부 의존**: `httpx`, `tenacity>=8.2.0`(`pyproject.toml:53`), `pydantic`, `prompts.py`.

## 상태·동시성
- `_client`(지연 생성 httpx 클라이언트, `:197-208`), `_rate_limit_state`, `_total_usage` 가 인스턴스 가변 상태다(`:171-173`). 락 없음 — 동시 `analyze_sentiment` 호출 시 사용량 합산이 경합할 수 있으나 단일 이벤트 루프에서는 `await` 사이 원자적이다.

## 에러 처리
- 키 없음: `ConfigurationError`(`:163-169`).
- 타임아웃: `httpx.Timeout(60.0)` 전 구간(`:202`).
- 재시도: `@retry(retry_if_exception_type((TimeoutException, ConnectError)), stop_after_attempt(3), wait_exponential(multiplier=1, min=1, max=30), reraise=True)`(`:301-306`)가 선언돼 있지만, 함수 본문이 같은 두 예외를 잡아 `OpenAIAPIError` 로 바꿔 던지므로(`:384-396`) tenacity 가 재시도 대상 예외를 보지 못한다. 실제 시도 횟수는 1회다. 429 는 즉시 `OpenAIAPIError(OPENAI_RATE_LIMIT)`(`:352-365`), 그 밖 비 200 도 즉시 실패(`:367-379`).
- 파싱: `JSONDecodeError`, `KeyError/IndexError`, `ValueError`(Pydantic 검증 포함)를 `OpenAIAPIError(OPENAI_INVALID_RESPONSE)` 로 감싼다(`:503-535`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:301-306`, `:384-396`, `:449-458` | 재시도가 죽은 코드다. 데코레이터 대상 예외가 함수 안에서 `OpenAIAPIError` 로 바뀌어 재시도가 한 번도 일어나지 않는다. `reraise=True` 라 `RetryError` 도 나지 않으므로 `:449-458` 분기는 도달 불가다. `_should_retry`(`:296-299`)와 `config.max_retries`(`:95`)도 쓰이지 않는다. 클래스 docstring 의 "Retry logic with exponential backoff"(`:121`)와 다르다. 레거시·비실매매라 영향은 MCP 도구 한정. | 쓸 거면 내부 `except` 를 없애고 tenacity 가 원 예외를 보게 한 뒤 바깥에서 감싼다. 429/5xx 도 재시도 대상에 넣는다. 안 쓸 거면 모듈을 제거한다. |
| 2 | Low | `:259-264` | 응답 헤더 `x-ratelimit-remaining-*` 를 `int()` 로 바로 변환한다. 숫자가 아니면 `ValueError` 가 200 응답을 실패로 만든다. `reset-tokens` 헤더는 무시되고, `:271-273` 은 `__import__("datetime")` 우회를 쓴다. | `try/except ValueError` 로 감싸고 `timedelta` 를 정상 임포트한다. |
| 3 | Low | `:35-42`, `:250-253` | 2024년 단가 하드코딩, 모르는 모델은 gpt-4o-mini 단가로 추정한다. | 비용 추정이 필요하면 설정으로 뺀다. 레거시면 제거. |
| 4 | Low | 모듈 전체 | CLAUDE.md 는 뉴스 LLM 판정을 `claude-haiku-5-5` 로 한정한다. 이 클라이언트는 다른 LLM 감성 판정 경로로 MCP 도구(`interfaces/mcp/tools.py:575`)와 `news_analysis` 핸들러(`application/handlers/news_analysis.py:222`)에 살아 있다. 실매매 데몬은 쓰지 않는다. | 제거하거나, MCP 도구가 `AnthropicClient` 를 쓰도록 바꾼다. 남긴다면 README 의 stub 목록에 적는다. |

## 테스트
- 이 모듈을 임포트하는 테스트 없음(Grep `OpenAIClient` in `tests/`: 0건).
- 빈 시나리오: 전부(재시도, 429, 파싱, 헤더 파싱).

## 관련
- `./prompts.py.md`, `./anthropic_client.py.md`
- `../../interfaces/mcp/tools.py`, `../../interfaces/mcp/mcp_server.py`, `../../application/handlers/news_analysis.py`
