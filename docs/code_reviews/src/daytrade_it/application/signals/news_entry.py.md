# `src/daytrade_it/application/signals/news_entry.py`

> 기준 커밋 `a5f240c` · 106줄 · 계층: application · 실매매 경로: 예

## 역할
판정이 끝난 (기사, 종목) 쌍을 진입 후보로 바꾸는 규칙을 한곳에 모은 모듈이다. 라이브 폴러(`scripts/news_signal_poller.py:480`)와 리플레이(`application/replay/day_replay.py:314`, `:320`)가 같은 함수를 불러 같은 판단을 하게 하려는 목적이다(`:1-7`). 새 규칙은 없고, 강세 판정 → 뉴스 신호 → 추격 금지 필터 → 합성 신호 경로를 옮겨 놓았다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `EntryCandidate` | frozen dataclass | `(signal: TradingSignal, surprise: int, score: float)` | `rank_batch` 정렬 키를 함께 든 후보 (`:30-36`) |
| `tradable_tickers` | 함수 | `(article, stocks, stale_before, expires_at, now) -> list[(Ticker, StockInfo)]` | 신선도·세션·종목 마스터 검사 (`:39-53`) |
| `build_entry_candidate` | 함수 | `(article, ticker, features, broker, db_client, gen, expires_at) -> EntryCandidate\|None` | 합성 BUY 후보 (`:56-106`) |

## 데이터 흐름
- **입력**: `build_entry_candidate` ← `scripts/news_signal_poller.py:480`, `day_replay.py:320`. `tradable_tickers` ← `day_replay.py:314`(라이브는 같은 검사를 `process_article` 에 따로 둔다, `scripts/news_signal_poller.py:549-555`). `ArticleFeatures`(Claude v2 판정), `NewsArticle`(aware datetime), `expires_at`(오늘 15:20 KST).
- **처리**: `features.to_sentiment()` → 강세 아니면 None(`:71-75`) → `gen.generate_from_news(article 의 tickers 를 이 종목 하나로 바꾼 사본)`(`:76-80`) → `generate_no_chase_confirmation`(`:81-83`) → `gen.combine_signals`(`:84-86`) → 합성 신호에 `news_article_id`, `expires_at`, 메타데이터(prompt_version, 제목 200자, subject, material_type, surprise, news_score, pre_entry_move, prev_close 3종)를 덮어씀(`:87-105`).
- **출력/부작용**: `EntryCandidate` 또는 None. 직접 부작용 없음(필터가 호가 조회·DB 읽기·로그를 한다).
- **외부 의존**: `SignalGenerator`, `entry_filter`, `anthropic_client.PROMPT_VERSION`.

## 상태·동시성
없음.

## 에러 처리
잡지 않는다. 필터의 브로커·DB 예외는 호출자에게 그대로 올라가고, 호출자가 로그 후 진입 없음으로 처리한다(`:66-69`; `scripts/news_signal_poller.py:483-485`, `day_replay.py:329-332`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `news_entry.py:39-53`; `scripts/news_signal_poller.py:549-555` | `tradable_tickers` 가 "폴러를 그대로 따른다"고 하지만 폴러는 이 함수를 쓰지 않고 같은 조건을 따로 구현한다. 한쪽만 바뀌면 리플레이 동등성이 조용히 깨진다. | 폴러 `process_article` 이 `tradable_tickers` 를 부르게 한다. |
| 2 | Low | `news_entry.py:106` | `int(features.surprise)` 는 `ArticleFeatures.surprise: int`(`infrastructure/external/anthropic_client.py:112`) 계약에 기댄다. 리플레이 입력은 아카이브 dict 에서 만들어지므로(`replay/events.py:60-61`) 옛 아카이브에 값이 비면 여기서 예외가 나고 리플레이가 그 쌍을 `filter_failed` 로 센다(미확인: 옛 아카이브의 결측 여부). | 결측이면 0 으로 보는지 명시한다. |

## 테스트
- `tests/unit/application/signals/test_news_entry.py`(3건): 신선도·종목·세션 검사, 강세·상한 이하 쌍의 합성 신호와 메타데이터, 비강세·추격 쌍 None.
- 비어 있는 시나리오: `combine_signals` 가 None 을 내는 경우, 필터 예외 전파.

## 관련
- [`src/daytrade_it/application/signals/entry_filter.py`](../../../../../../src/daytrade_it/application/signals/entry_filter.py)
- [`scripts/news_signal_poller.py`](../../../../../../scripts/news_signal_poller.py)
- [`src/daytrade_it/application/replay/day_replay.py`](../../../../../../src/daytrade_it/application/replay/day_replay.py)
