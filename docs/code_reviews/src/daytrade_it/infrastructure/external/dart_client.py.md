# `src/daytrade_it/infrastructure/external/dart_client.py`

> 기준 커밋 `a5f240c` · 188줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
DART OpenAPI 공시 목록을 `krx_news_client.DartScraper` 로 받아 이번 세션에 처음 본 공시만 도메인 `NewsArticle` 로 바꾼다(`dart_client.py:1-18`, `:103-188`). `disclosure_type` 을 엔티티에 실어 두기만 하고 심각도 분류는 하지 않는다(`:10-12`). 호출자는 `NewsPoller` 뿐이고(`news_poller.py:26,74,199`) `NewsPoller` 자체가 런타임에서 쓰이지 않으므로 실매매 경로가 아니다. 진입 리스크 게이트의 DART 확인은 별개 모듈 `dart_disclosure_db.py` 가 한다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DART_DISCLOSURE_NAMESPACE` | 상수 | `UUID` | 공시 id → uuid5 네임스페이스(`:38`) |
| `DartQuotaExceededError` | 재수출 | 라이브러리 예외 | 일일 쿼터(status 020) 소진(`:24`, `:55-60`) |
| `map_dart_disclosure_to_domain` | 함수 | `(KrxDisclosure) -> NewsArticle` | 내용 합성, 유효 티커만(`:63-100`) |
| `DartClient` | 클래스 | `(api_key=None, scraper=None)`; `async poll_once()`; `clear_seen_ids()`; `seen_count`; `close()` | 폴링 + 중복 제거(`:103-188`) |

## 데이터 흐름
- **입력**: `NewsPoller.__init__`(`news_poller.py:74`), `NewsPoller._poll_dart`(`news_poller.py:199`). 키는 인자 또는 `settings.krx_news.dart_api_key`(env `GPTQ_KRX_NEWS_DART_API_KEY`, 기본 빈 값 — `shared/config/settings.py:246-253`).
- **처리**: `poll_once`(`:154`) → `DartScraper.scrape_disclosures()`(`:168`) → `Deduplicator.filter_new`(`:179`, 키 = `Disclosure.id` `:43-50`) → `map_dart_disclosure_to_domain`(`:188`): `uuid5(..., disclosure.id)`(`:72`), 내용 = `회사: 공시유형 또는 제목`(`:74-77`), 제목 폴백(`:92`), `disclosure_type` 빈 문자열은 `None`(`:99`).
- **출력/부작용**: 도메인 기사 리스트, 인메모리 seen 캐시 갱신, info 로그(`:181-186`). 키 존재 여부만 로그에 남긴다(`:130-133`) — 키 값은 남기지 않는다.
- **외부 의존**: `krx_news_client>=0.4.0`(`DartScraper`, `Deduplicator`, `Disclosure`). 공시 범위("오늘·어제")와 `published_at` 시간대는 라이브러리 정의(미확인).

## 상태·동시성
- `_seen` dedup 캐시가 세션 동안 커진다(`:128`, `:179`). 락 없음.
- `DartScraper` 의 httpx 클라이언트를 `close()` 로 닫는다(`:141-143`).

## 에러 처리
- `DartQuotaExceededError` 는 경고 후 그대로 올린다(`:169-171`). 그 밖의 모든 예외는 `DartAPIError(error_code=DART_API_ERROR)` 로 감싼다(`:172-177`). `asyncio.CancelledError` 는 `BaseException` 이라 감싸지 않는다.
- 타임아웃·재시도(라이브러리 `BaseScraper`, krx_news_client 0.4.0 `scrapers/base.py:56-60,117-145`, 레포 밖): 타임아웃 15초, 최대 3회, 5xx·전송 오류는 2초·4초, 429 는 10초·20초 대기. DART 는 스로틀 0초(`scrapers/dart.py:117-118`). 쿼터 020 시 키 순환은 라이브러리 주석에 언급(`scrapers/dart.py:112`, 미확인).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:126-127` | 키가 빈 문자열이어도 `DartScraper(api_key="")` 를 만든다. `NewsPoller` 는 호출 전에 키를 확인해 피하지만(`news_poller.py:195-197`) 직접 쓰는 호출자는 매 폴링마다 DART 에러를 받는다. | 키가 비었으면 생성 시 경고하거나 `poll_once` 에서 즉시 `[]`/명시적 예외. |
| 2 | Low | 모듈 전체 | 런타임 호출자가 없다(`NewsPoller` 미사용). 진입 게이트는 scalp-it `data/dart.db` 를 읽는 `dart_disclosure_db.py` 가 맡는다. | 미사용 코드로 표시하거나 제거 후보로 둔다. |

## 테스트
- `tests/unit/infrastructure/test_dart_client.py`: 매핑(`:67-108`), dedup(`:110-156`), 예외 감싸기·쿼터 그대로 전파·close(`:158-180`).
- 간접: `tests/unit/infrastructure/test_news_poller.py`(가짜 DART 클라이언트).
- 빈 시나리오: 빈 키로 생성한 뒤 `poll_once`. `ticker` 가 없는 공시의 매핑(빈 티커 리스트)을 다루는지는 미확인.

## 관련
- `./news_poller.py.md`, `./dart_disclosure_db.py.md`, `./toss_news_client.py.md`
