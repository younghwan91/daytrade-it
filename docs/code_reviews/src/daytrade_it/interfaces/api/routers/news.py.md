# `src/daytrade_it/interfaces/api/routers/news.py`

> 기준 커밋 `a5f240c` · 215줄 · 계층: interfaces · 실매매 경로: 아니오

## 역할
`/api/v1/news` REST 라우터(`src/daytrade_it/interfaces/api/main.py:369`)다. gpt-quant-v2 레거시 자리표시자로, 세 엔드포인트 모두 DB·뉴스 소스를 조회하지 않는다: 목록은 항상 빈 페이지(`news.py:146-152`), 단건은 항상 404(`news.py:167-168`), 분석 요청은 티커 검증 후 "0건" 202 응답(`news.py:201-215`). 이 레포의 실제 뉴스 파이프라인(토스·DART 수집 → Anthropic 판정, `scripts/news_signal_poller.py`)과 연결되지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `router` | `APIRouter` | (`news.py:21`) | prefix `/api/v1/news` |
| `SentimentResponse` | pydantic class | `score∈[-1,1], label: SentimentLabel, confidence∈[0,1]` (`news.py:29-34`) | |
| `NewsArticleResponse` | pydantic class | `id, title, content, summary, source, url: HttpUrl, published_at, tickers, sentiment, is_analyzed, analysis_result, created_at, updated_at` (`news.py:37-55`) | |
| `NewsAnalyzeRequest` | pydantic class | `ticker(6자), hours∈[1,168]=24, force_reanalyze=False` (`news.py:58-75`) | |
| `NewsAnalyzeResponse` | pydantic class | `ticker, articles_found/analyzed/skipped, average_sentiment, analysis_id, message` (`news.py:78-87`) | |
| `NewsListSummary` | pydantic class | (`news.py:90-98`) | 사용처 없음 |
| `list_news` | GET `""` | `(db, user, ticker?, hours∈[1,720], sentiment?, analyzed_only, page, page_size) -> PaginatedResponse[NewsArticleResponse]` (`news.py:106-152`) | 항상 빈 페이지 |
| `get_news_article` | GET `/{article_id}` | `(article_id: UUID) -> NewsArticleResponse` (`news.py:155-168`) | 항상 404 |
| `analyze_news` | POST `/analyze` (202) | `(NewsAnalyzeRequest) -> NewsAnalyzeResponse` (`news.py:171-215`) | `Ticker` 검증 후 0건 응답 |

## 데이터 흐름
- **입력**: HTTP. 등록 `main.py:369`. 테스트 `tests/integration/test_api_news.py`.
- **처리**: `analyze_news` 만 `Ticker(value=...)`(6자리 숫자 정규식, `src/daytrade_it/domain/value_objects/ticker.py:22-33`)로 검증하고 pydantic `ValidationError` 를 400 으로 바꾼다(`news.py:193-199`).
- **출력/부작용**: 없음(DB·네트워크 접근 없음).
- **외부 의존**: `fastapi`, `pydantic`, `domain.value_objects.{sentiment,ticker}`.

## 상태·동시성
없음.

## 에러 처리
`analyze_news` 의 티커 형식 오류 → 400. 그 외 pydantic 요청 검증은 FastAPI 기본 422.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `news.py:171-215` | 202 Accepted 와 "News analysis initiated" 를 돌려주지만 어떤 작업도 큐에 넣지 않는다. 호출자는 분석이 진행 중이라고 오인한다 | 미구현이면 501 을 돌려준다 |
| 2 | Low | `news.py:146-152`, `167-168` | 목록·단건이 실제 데이터와 무관하게 빈 결과·404 를 낸다. "기사가 없다"와 "미구현"을 구분할 수 없다 | 501 또는 문서에 stub 명시 |
| 3 | Low | `news.py:115-120` | `list_news` 의 `ticker` 는 길이만 검사하고 숫자 형식은 검사하지 않는다(`analyze_news` 와 불일치) | `pattern=r"^\d{6}$"` |
| 4 | Low | `news.py:54-55` | pydantic v2 에서 deprecated 인 `class Config` 사용 | `model_config = ConfigDict(from_attributes=True)` |

## 테스트
`tests/integration/test_api_news.py`(3건). 비어 있는 시나리오: 비숫자 6자 티커, `sentiment` 필터, `analyze_news` 의 400 경로.

## 관련
- [`../main.py`](../main.py.md), [`../schemas.py`](../schemas.py.md)
- `../../../../../../../scripts/news_signal_poller.py` — 실제 뉴스 판정 경로
