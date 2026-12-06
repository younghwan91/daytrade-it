# `src/daytrade_it/infrastructure/external/toss_news_client.py`

> 기준 커밋 `a5f240c` · 251줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
토스증권 대시보드 뉴스(비공식 API)를 `krx_news_client.TossScraper` 로 폴링하고, 이번 세션에 처음 본 기사만 도메인 `NewsArticle` 로 바꿔 돌려준다(`toss_news_client.py:1-26`, `:106-188`). 장중 데몬의 유일한 뉴스 입력이다(`scripts/news_signal_poller.py:762`, `:816`). 기사 상세(전문) 엔드포인트를 원본 dict 로 받아 `data/toss_detail/` 보관용과 v4 그림자 판정용 본문을 만드는 헬퍼도 있다(`:212-251`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `TOSS_NEWS_NAMESPACE` | 상수 | `UUID` | 라이브러리 기사 id → 도메인 uuid5 네임스페이스(`:54`). 리플레이도 쓴다(`scripts/eval/build_replay_events.py:49`) |
| `map_toss_article_to_domain` | 함수 | `(KrxNewsArticle) -> NewsArticle` | 내용 폴백·유효 티커만 남긴다(`:70-103`) |
| `TossNewsClient` | 클래스 | `(poll_interval=None, scraper=None)`; `async poll_once() -> list[NewsArticle]`; `async poll_forever(max_iterations=None)`; `clear_seen_ids()`; `seen_count` | 폴링 + 중복 제거(`:106-209`) |
| `TOSS_NEWS_DETAIL_URL` | 상수 | 라이브러리 `NEWS_DETAIL_URL` 재수출 | 상세 엔드포인트(`:218`) |
| `news_id_from_article_url` | 함수 별칭 | `(url) -> str \| None` | 라이브러리 `news_id_from_url`(`:221`) |
| `fetch_article_detail` | async 함수 | `(client: httpx.AsyncClient, url: str) -> dict \| None` | 상세 원본 `result.kr` + `news_id`(`:224-246`) |
| `extract_full_body` | 함수 | `(detail: dict, max_chars=3000) -> str` | 본문 블록 텍스트(`:249-251`) |

## 데이터 흐름
- **입력**: `scripts/news_signal_poller.py:762`(`TossNewsClient()` 컨텍스트), `:816`(`poll_once`), `:559`(`fetch_article_detail(http, str(article.url))`, `http` 는 `timeout=15` 클라이언트 `:763`), `:564`(`extract_full_body`). `NewsPoller` 가 감싸 쓰지만 런타임 호출자는 없다(`news_poller.py:73`). 라이브러리 기사 `published_at` 의 시간대는 라이브러리 정의를 따른다(미확인).
- **처리**: `poll_once`(`:159`) → `TossScraper.scrape_news()`(`:171`, `strict` 기본 False) → `Deduplicator.filter_new`(`:179`, 키 = 라이브러리 `article.id` `:61-67`) → `map_toss_article_to_domain`(`:188`): `uuid5(TOSS_NEWS_NAMESPACE, article.id)`(`:77`), `content = content or summary or title or 폴백`(`:79`), 6자리가 아닌 티커는 debug 로그 후 버림(`:82-91`).
  상세: `news_id_from_url`(`:235`) → GET `NEWS_DETAIL_URL`(`:239`) → `is_success` 확인(`:243`) → `resp.json()["result"]["kr"]` + `news_id`(`:245-246`).
- **출력/부작용**: 도메인 기사 리스트. 인메모리 seen 캐시 갱신. info 로그 `fetched/new/seen_total`(`:181-186`). 파일 쓰기는 호출자가 한다(`scripts/news_signal_poller.py:560-563`).
- **외부 의존**: `krx_news_client>=0.4.0`(`pyproject.toml:45`, lock 0.4.0) 의 `TossScraper`, `Deduplicator`, `NEWS_DETAIL_URL`, `extract_body_text`, `news_id_from_url`. 설정 `settings.krx_news.toss_poll_interval_seconds`(기본 180초, `shared/config/settings.py:254-259`).

## 상태·동시성
- `TossNewsClient._seen`: 프로세스 수명 동안 커지는 인메모리 dedup 캐시(`:136`, `:179`). 재시작하면 비워진다 — 데몬은 실매매 모드에서 DB 조회로, 종이 모드에서 인메모리 `paper_seen` 으로 보완한다(`scripts/news_signal_poller.py:352-368`, `:759`).
- `TossScraper` 가 소유한 httpx 클라이언트를 `close()` 로 닫는다(`:146-148`).
- `poll_forever` 는 `asyncio.sleep(poll_interval)` 루프(`:190-209`). 데몬은 이를 쓰지 않고 자체 루프에서 `poll_once` 를 부른다.

## 에러 처리
- `poll_once`: `scrape_news()` 에서 새는 모든 예외를 `TossNewsAPIError` 로 감싼다(`:170-177`). 그러나 라이브러리가 `strict=False` 에서 피드별 예외를 모두 잡고 로그만 남기므로(krx_news_client 0.4.0 `scrapers/toss.py:123-130`, 레포 밖) 토스 전체 장애도 보통 예외 없이 `[]` 가 된다.
- 타임아웃·재시도(라이브러리 `BaseScraper`, `scrapers/base.py:56-60,117-145`, 레포 밖): 요청당 타임아웃 15초, 최대 3회. 429 는 `min(60, 2**attempt*5)` = 10초·20초 대기, 5xx 는 `2**attempt` = 2초·4초, 전송 오류도 2초·4초. 4xx(429 제외)는 즉시 실패. 요청 전 0.5~1.5초 무작위 스로틀(`scrapers/toss.py:106-107`). 피드 3개를 순차로 부른다.
- `fetch_article_detail`: `httpx.HTTPError` 만 잡아 `None`(`:238-242`), 비성공 상태는 `None`(`:243-244`). 재시도 없음, 타임아웃은 호출자 클라이언트 값(데몬 15초, `scripts/news_signal_poller.py:763`). `resp.json()` 의 `JSONDecodeError`, 최상위가 dict 가 아닐 때의 `AttributeError`, `kr` 가 dict 가 아닐 때 `{**detail}` 의 `TypeError` 는 잡지 않는다(`:245-246`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:243-246` | 200 응답 본문이 JSON 이 아니거나 모양이 다르면 예외가 샌다. 데몬은 `process_article` 을 try 없이 부르므로(`scripts/news_signal_poller.py:823-838`) 예외가 `run` 을 빠져나가 프로세스가 죽고(`:847` finally), 셸 루프가 5초 뒤 재시작한다(`scripts/news_signal_daemon.sh:100-102`). 재시작하면 seen 캐시와 종이 모드 `paper_seen` 이 비어 이미 판정한 쌍을 다시 판정할 수 있고(크레딧, JudgmentLog 쪽 중복 방지 여부는 미확인), 같은 기사가 계속 같은 응답을 주면 재시작이 반복된다. 테스트는 `{"result": None}`·404·500·연결 오류만 다룬다(`tests/unit/infrastructure/test_toss_news_client.py:286-310`). | `:245` 를 `try: payload = resp.json() except ValueError: return None` 로 감싸고, `isinstance(payload, dict)`·`isinstance(detail, dict)` 를 확인한다. 비 JSON 200 과 list 본문 테스트를 추가한다. 데몬 쪽에서도 기사 단위 예외를 잡는 것이 맞다(별도 파일). |
| 2 | Medium | `:171` | `scrape_news()` 를 `strict=False` 로 불러 토스 전체 장애(엔드포인트 변경, 차단, 3개 피드 모두 실패)가 "새 기사 0건"과 구분되지 않는다. `TossNewsAPIError` 경로(`:172-177`)는 사실상 발생하지 않고, `NewsPoller` 회로 차단기도 열리지 않는다(`news_poller.py:154-181`). 데몬이 하루 종일 아무것도 판정하지 못해도 경보가 없다. 판정 실패에는 연속 실패 감지가 있는 것과 대조된다(`scripts/news_signal_poller.py:381-406`). | `scrape_news(strict=True)` 로 부르거나, `fetched == 0` 이 연속 N회면 warning/critical 로 올린다. 피드별 성공 수를 로그에 남긴다. |
| 3 | Medium | `:171`(라이브러리 재시도 예산) | 최악 지연: 피드 3개 × (스로틀 ≤1.5초 + 15초×3회 + 백오프 2+4초) ≈ 155초, 429 면 피드당 대기 30초가 더해진다. 데몬은 이 `await` 동안 메인 루프가 멈춰 청산 관리 `trader.manage()`(`scripts/news_signal_poller.py:782`)를 부르지 못한다. 지금은 `--paper` 라 실주문 영향은 없다. | 폴링을 별도 태스크로 분리하거나 `asyncio.wait_for` 로 폴링 전체 예산(예: 20초)을 건다. 또는 `TossScraper(timeout=…, max_retries=…)` 를 데몬 용도에 맞게 줄인다(생성자 인자 지원 여부 미확인). |
| 4 | Low | `:136`, `:179` | seen 캐시가 세션 동안 무한히 커진다. 대시보드 스냅샷이 ~76건이고 데몬이 매일 재시작하므로 실해는 작다. | 현행 유지 가능. 장기 실행 용도가 생기면 크기 상한을 둔다. |

## 테스트
- `tests/unit/infrastructure/test_toss_news_client.py`: 매핑(`:74-118`), dedup(`:120-183`), 스크레이퍼 예외 감싸기·close(`:185-200`), 상세 헬퍼 위임(`:202-250`), `fetch_article_detail` 정상·None·전송 오류(`:252-310`).
- 간접: `tests/unit/infrastructure/test_news_poller.py`(가짜 Toss 클라이언트), `tests/unit/scripts/test_news_signal_poller.py`.
- 빈 시나리오: 200 비 JSON/list 본문, `kr` 가 dict 가 아닌 경우, 전 피드 실패 시 `[]` 반환(침묵 장애), 폴링 지연 상한.

## 관련
- `./news_poller.py.md`, `./dart_client.py.md`
- `../../../../../scripts/news_signal_poller.py`, `../../../../../scripts/news_signal_daemon.sh`
- `../../../../../docs/spikes/002-toss-reliability.md`
