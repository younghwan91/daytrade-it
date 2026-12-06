# `src/daytrade_it/infrastructure/external/anthropic_client.py`

> 기준 커밋 `a5f240c` · 391줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
뉴스 기사 1건 × 종목 1개 쌍을 Claude Messages API 로 판정해 고정 스키마 필드(`ArticleFeatures`)를 받고, 결정적 공식으로 점수·`Sentiment` 로 바꾸는 판정기다(`anthropic_client.py:1-30`). 프롬프트 `v2` 는 `scripts/eval/eval_news_prompts.py` 의 평가 프롬프트와 글자 단위로 같아야 하며 테스트가 이를 강제한다(`tests/unit/infrastructure/test_anthropic_client.py:169-187`). 장중 데몬 `scripts/news_signal_poller.py` 가 신호의 유일한 근거로 쓰므로(`scripts/news_signal_poller.py:372-380`) 실매매 경로에 있다. SDK 없이 httpx 로 직접 호출한다(`anthropic_client.py:24`, `:341-352`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `PROMPT_VERSION` | 상수 | `"v2"` | 판정 기록에 남는 프롬프트 버전(`:47`) |
| `MATERIAL_TYPES` 외 `*_LEVELS` | 상수 | `tuple[str, ...]` | 범주형 필드 허용값(`:51-65`) |
| `SIGNAL_THRESHOLD` | 상수 | `0.15` | \|score\| 초과면 BULLISH/BEARISH, BUY 문턱(`:95`) |
| `SchemaError` | 예외 | `ValueError` 하위 | 스키마 위반 — 재시도 신호(`:98-99`) |
| `ArticleFeatures` | frozen dataclass | 필드 10개 | `magnitude()`·`score()`·`to_sentiment()`(`:102-152`) |
| `parse_features` | 함수 | `(raw: str \| dict) -> ArticleFeatures` | JSON 추출·허용값 검증(`:191-212`) |
| `build_prompt` | 함수 | `(*, code, name, market, sector, title, body, category, full_body=False) -> (system, user)` | v2/v4 프롬프트 조립(`:258-280`) |
| `DEFAULT_MODEL` | 상수 | `"claude-haiku-5-5"` | 모델 ID(`:285`) |
| `request_payload` | 함수 | `(model, system, user) -> dict` | Messages API 요청 본문(`:290-307`) |
| `response_text` | 함수 | `(body: dict) -> str` | 첫 `text` 블록(`:310-315`) |
| `AnthropicClient` | 클래스 | `(api_key=None, model=DEFAULT_MODEL)`; `async score_article(...) -> ArticleFeatures` | 비동기 클라이언트(`:318-391`) |

## 데이터 흐름
- **입력**: 호출자 — `scripts/news_signal_poller.py:372-380`(v2, `body=article.summary or article.content`), `:430-438`(v4 그림자, `full_body=True`, 기본 꺼짐 `:243`), `scripts/eval/build_replay_events.py:143-164`(재판정 루프). `request_payload`·`response_text` 만 `scripts/eval/eval_news_prompts.py:41,312-315` 가 쓴다. `ArticleFeatures`·`SIGNAL_THRESHOLD`·`PROMPT_VERSION` 은 `src/daytrade_it/application/signals/news_entry.py:20`, `src/daytrade_it/application/replay/events.py:23`, `scripts/eval/forward_gate.py:42` 가 쓴다. 입력은 문자열(종목코드 6자리, 회사명, 시장, 업종, 제목, ~300자 요약 또는 최대 3000자 본문).
- **처리**: `score_article`(`:354`) → `build_prompt`(`:367-376`, `_SYSTEM` `:217-223` + `_USER_TEMPLATE` `:225-247`) → 최대 3회(`_MAX_RETRIES=2`, `:287`, `:378`) `_complete`(`:341-352`: POST `https://api.anthropic.com/v1/messages`, `anthropic-version: 2023-06-01`) → `response_text`(`:310-315`) → `parse_features`(`:191-212`: `_extract_json_object` `:155-172` 의 중괄호 깊이 스캔 → 필드 존재 검사 → 범주/정수/불리언 허용값 검사). 점수는 `ArticleFeatures.score()`(`:126-134`): `mention` 이면 0, `direction × strength/3 × (0.5 + 0.5·magnitude)`, `repeat` 이면 ×0.5, [-1,1] 절단.
- **출력/부작용**: `ArticleFeatures` 반환. 네트워크 POST 1~3회. 스키마 위반 시 `logger.warning`(`:384-388`). DB·파일 쓰기 없음. `usage`(캐시 적중 토큰 포함)는 읽지 않고 버린다(`:352`).
- **외부 의존**: `httpx`, 환경 변수 `ANTHROPIC_API_KEY`(`:325`), `daytrade_it.domain.value_objects.Sentiment`/`SentimentLabel`, `ExternalAPIError`.

## CLAUDE.md LLM 규칙 대조
| 규칙 | 결과 | 근거 |
|---|---|---|
| 모델 `claude-haiku-5-5` 만 | 준수 | `:285`, 테스트 `test_anthropic_client.py:193-194` |
| `thinking: {type: "disabled"}` | 준수 | `:305` |
| temperature 미전송 | 준수 | `:301-307` 에 키 없음, 테스트 `:197-208` |
| 고정 지시문은 `cache_control` 붙은 `system`, 건마다 다른 부분만 user, 지시문을 기사 뒤에 두지 않는다 | **위반** | `system` 에는 4줄 규칙만 있다(`:217-223`). 필드 정의·출력 형식 예시 등 고정 지시문 대부분이 user 메시지의 기사 **뒤**에 있다(기사 `:227-229`, 지시문 `:231-247`). 지시문 안에 `{name}` 이 끼어 있어(`:231-242`) 그대로는 system 으로 옮길 수 없다 |
| 캐시가 실제로 걸리는지(`usage.cache_read_input_tokens`) | **미충족** | `_SYSTEM` 은 약 200자로 5.5 최소 캐시 접두 512토큰 미만이라 캐시되지 않는다고 docstring 이 스스로 적는다(`:297-299`). `usage` 를 기록하지 않아 확인 수단도 없다(`:352`) |
| 재판정·평가는 Batch API | **클라이언트에 배치 경로 없음** | 동기 `/v1/messages` 단건 호출만 있다(`:341-352`). 그 결과 재판정 스크립트가 동기 루프로 돈다: `scripts/eval/build_replay_events.py:143-164`(`score_article` 순차 루프), `scripts/eval/eval_news_prompts.py:309-315`(세마포어 병렬 동기 호출). 장중 데몬의 동기 호출은 CLAUDE.md 가 허용하는 예외다 |

## 상태·동시성
- `AnthropicClient` 는 `httpx.AsyncClient(timeout=30.0)` 하나를 생성 시점에 만들어 보유한다(`:330`). 닫기는 `close`/`__aexit__`(`:332-339`). 공유 가변 상태는 이 연결 풀뿐이다.
- 모듈 수준 상수·dataclass 는 불변이다. 락·스레드 없음.
- 호출자 데몬은 기사·종목 쌍을 메인 루프 안에서 순차 `await` 하므로(`scripts/news_signal_poller.py:823-838`), 판정 지연이 그동안 `trader.manage()`(`scripts/news_signal_poller.py:782`) 호출을 늦춘다.

## 에러 처리
- 키 없음: 생성자에서 `ExternalAPIError("ANTHROPIC_API_KEY not set")`(`:326-327`).
- HTTP: `response.raise_for_status()`(`:351`) 의 `httpx.HTTPStatusError`, 타임아웃·연결 오류(`httpx.TimeoutException`/`httpx.RequestError`)를 **잡지도 감싸지도 않고** 그대로 올린다. 429·529(overloaded)·5xx 에 대한 재시도·백오프가 없다.
- 타임아웃: connect/read/write/pool 각 30초(`:330`). 한 쌍 최악 지연 = 3회 × 30초 = 90초.
- 스키마: `SchemaError` 만 재시도한다 — 같은 요청을 지연 없이 최대 3회(`:378-388`), 다 실패하면 `ExternalAPIError`(`:389-391`). 빈 응답(thinking 만 온 경우 `response_text` 가 `""`, `:315`)도 `SchemaError` 로 재시도된다. `stop_reason == "max_tokens"` 로 잘린 JSON 도 구분 없이 같은 요청을 반복한다.
- JSON 파싱: `_extract_json_object` 는 첫 `{` 부터 깊이 0 이 될 때까지 자른다(`:155-172`). 문자열 안 중괄호는 고려하지 않지만 스키마 값이 열거형·정수라 실해는 없다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:217-247`, `:290-307` | CLAUDE.md "프롬프트 캐싱 의무" 위반: 고정 지시문(필드 정의·형식 예시)이 user 메시지의 기사 뒤에 있고, system 은 512토큰 미만이라 캐시가 전혀 걸리지 않는다. 비용·지연만의 문제이고 판정 결과에는 영향이 없다. | 필드 정의를 `{name}` 없이 "이 종목" 기준으로 다시 써서 system 으로 옮기면 512토큰을 넘는다. 단 v2 는 평가된 프롬프트라(`test_anthropic_client.py:169-187`) 바꾸려면 새 버전(v5)으로 사전등록·재평가해야 한다. 그전까지는 위반을 CLAUDE.md 나 docstring 에 예외로 적는다. |
| 2 | Medium | `:341-352` | 429/529/5xx·타임아웃에 재시도·백오프가 없다. 데몬은 연속 10회 실패(`scripts/news_signal_poller.py:253`)에 신규 진입 정지 파일을 쓴다(`scripts/news_signal_poller.py:381-406`). 529 과부하가 몇 분 이어지면 수동으로 지울 때까지 그날 판정·종이 기록이 멈춘다(그 기록이 지금 이 프로젝트의 병목이다, `scripts/news_signal_poller.py:797` 주석). | `_complete` 에서 429/529/5xx/`TimeoutException` 만 `retry-after` 를 따르는 지수 백오프로 2~3회 재시도한다(400/401 은 재시도하지 않는다). 예산은 데몬 루프 지연과 맞춘다. |
| 3 | Medium | `:341-352`(배치 경로 부재) | Batch API 의무에 맞는 진입점이 없어 재판정 스크립트가 동기 루프로 돈다(`scripts/eval/build_replay_events.py:143-164`, `scripts/eval/eval_news_prompts.py:309-315`). | `request_payload` 를 재사용하는 `messages/batches` 제출·폴링·결과 원장 헬퍼를 이 모듈이나 공용 모듈에 두고(참고: quant-airflow `collectors/news_judge.py`), 재판정 스크립트를 그쪽으로 옮긴다. |
| 4 | Low | `:351-352` | HTTP 오류가 `ExternalAPIError` 로 감싸지지 않는다. `build_replay_events.py:158` 는 `ExternalAPIError` 만 잡으므로 HTTP 429 한 번에 실행 전체가 중단된다(캐시는 쌍마다 append 되므로 진행분은 남는다). 또 4xx 응답 본문(오류 사유)이 로그에 남지 않는다. | `httpx.HTTPError` 를 `ExternalAPIError(status_code=…, response_body=…)` 로 감싼다(`ExternalAPIError` 가 이미 두 인자를 받는다, `shared/errors/exceptions.py:325-338`). |
| 5 | Low | `:352` | 응답의 `usage`·`stop_reason` 을 버린다. CLAUDE.md 가 요구하는 `cache_read_input_tokens` 확인과 `max_tokens` 절단 구분이 불가능하다. | `_complete` 가 `usage`·`stop_reason` 을 debug 로그로 남기거나 반환한다. `stop_reason == "max_tokens"` 는 같은 요청을 반복하지 말고 바로 실패 처리한다. |
| 6 | Low | `:378-388` | 스키마 재시도가 지연 없이 같은 요청을 다시 보낸다. 재시도 1회마다 크레딧이 든다. | 현행 유지 가능(temperature 기본값이라 표본이 달라진다). 재시도 횟수를 판정 기록에 남기면 비용 추적이 된다. |

## 테스트
- `tests/unit/infrastructure/test_anthropic_client.py`: 파싱·검증(`:38-77`), 프롬프트 내용(`:79-103`), 점수 규칙(`:105-167`), 평가 프롬프트 동일성(`:169-187`), 모델 ID·요청 모양(`:193-208`), thinking 블록 건너뛰기(`:211-221`), MockTransport 로 실제 요청 본문 확인(`:224-260`).
- 간접: `tests/unit/application/signals/test_news_entry.py:15`, `tests/unit/scripts/test_news_signal_poller.py:170`.
- 빈 시나리오: HTTP 429/529/5xx·타임아웃 동작, 스키마 3회 실패 후 `ExternalAPIError`, 빈 응답(thinking 만) 재시도, `max_tokens` 절단, 키 미설정 예외.

## 관련
- `../../../../../scripts/news_signal_poller.py`, `../../../../../scripts/eval/eval_news_prompts.py`, `../../../../../scripts/eval/build_replay_events.py`
- `../../application/signals/news_entry.py`, `../../application/replay/events.py`
- `../../../../../docs/research/2026-09-13-news-prompt-eval.md`
- `../../../../../CLAUDE.md` "뉴스 LLM 판정" 절
