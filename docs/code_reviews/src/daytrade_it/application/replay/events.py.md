# `src/daytrade_it/application/replay/events.py`

> 기준 커밋 `a5f240c` · 155줄 · 계층: application · 실매매 경로: 아니오

## 역할
리플레이 입력 단위 `ReplayEvent`(판정된 쌍 + 데몬이 그 쌍을 처리한 시각)를 정의하고 만든다. 데몬이 돈 날은 판정 아카이브(`data/news_judgments`)의 실제 `judged_at` 을, 데몬 이전 날은 kr_quant 기사 발행 시각 + 아카이브 중앙 지연을 폴 격자에 맞춘 시각을 쓴다(`:1-9`). 특징값은 저장된 v2 판정이라 리플레이가 모델을 다시 부르지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ReplayEvent` | frozen dataclass | key, article_id, ticker, name, market, sector, title, category, published_at, decide_at, batch_at, features, source | (`:30-44`) |
| `to_article` | 함수 | `(ReplayEvent) -> NewsArticle` | 본문=제목, tickers=그 종목 하나 (`:47-57`) |
| `features_of` | 함수 | `(ReplayEvent) -> ArticleFeatures` | 알려진 필드만 (`:60-61`) |
| `dump_events` / `load_events` | 함수 | `(path, events)` / `(path) -> list` | JSONL 왕복 (`:64-81`) |
| `events_from_archive` | 함수 | `(rows, poll_times, stocks) -> list[ReplayEvent]` | 아카이브 → 이벤트, 폴별 마지막 판정 + 1초를 `batch_at` 으로 (`:84-122`) |
| `median_detect_delay` | 함수 | `(rows) -> timedelta` | 09:00:30 이후 발행 기사의 발행→판정 지연 중앙값 (`:125-133`) |
| `schedule_detected` | 함수 | `(items, day, delay, poll_every, judge_gap) -> dict[(aid,ticker), (decide, batch)]` | 발행+지연을 폴 격자로 올림 (`:136-155`) |

## 데이터 흐름
- **입력**: `load_events` ← `scripts/eval/replay_parity.py:1169`. `events_from_archive`, `median_detect_delay`, `schedule_detected`, `dump_events` ← `scripts/eval/build_replay_events.py:189`, `:259-260`, `:270`, `:292`(그 파일 `:38-43` import). `to_article`, `features_of` ← `day_replay.py:311`, `:323`. 아카이브 행의 `judged_at` 은 폴러가 `dt.datetime.now(KST).isoformat()` 로 쓴다(`scripts/news_signal_poller.py:452`).
- **처리**: 아카이브는 `v2` 가 있는 행만, 키별 첫 행만(`:87-91`) → 판정 시각 정렬 → `bisect` 로 폴 번호 → 폴별 마지막 판정 시각(`:97-100`) → 이벤트. kr_quant 일자는 `max(발행+지연, 09:00:30)` 를 폴 주기로 올림하고 같은 폴 안에서 `judge_gap` 씩 벌린다(`:146-155`).
- **출력/부작용**: 이벤트 리스트, `dump_events` 는 파일 쓰기.
- **외부 의존**: 표준 라이브러리, `NewsArticle`, `ArticleFeatures`.

## 상태·동시성
없음.

## 에러 처리
`median_detect_delay` 는 장후 기사가 없으면 `ValueError`(`:131-132`). 그 밖에는 잡지 않는다(잘못된 행은 `KeyError`/`ValueError` 로 올라간다).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `events.py:129` | `pub.timetz().replace(tzinfo=None) >= FIRST_POLL` 은 발행 시각의 자기 시간대 벽시계로 09:00:30 과 비교한다. 아카이브 `published_at` 이 KST 가 아닌 오프셋(예: UTC)으로 저장돼 있으면 장전/장후 구분이 틀린다. 폴러는 토스 응답 값을 그대로 `isoformat()` 한다(`scripts/news_signal_poller.py:451`, 오프셋 미확인). | 비교 전에 `astimezone(KST)` 한다. |
| 2 | Low | `events.py:143-144` | `schedule_detected` 는 첫 항목의 tzinfo 로 09:00:30 을 만든다. 호출자가 KST 로 바꿔 넘기므로(`scripts/eval/build_replay_events.py:190`) 지금은 맞지만 함수 계약으로는 보장되지 않는다. | 내부에서 KST 로 고정한다. |
| 3 | Low | `events.py:94-95` | 첫 폴 시각보다 이른 판정은 폴 번호 −1 로 한데 묶인다. `poll_times` 가 판정 시각을 덮지 못하면 batch_at 이 조용히 틀어진다. | 범위를 벗어나면 예외를 낸다. |

## 테스트
- `tests/unit/application/replay/test_events.py`(5건): 아카이브 dedup·폴 배치, 장전 무시 지연, 장후 없음 예외, 폴 격자 스냅, JSONL 왕복.
- 비어 있는 시나리오: UTC 오프셋 `published_at`(#1), 폴 범위 밖 판정(#3).

## 관련
- [`scripts/eval/build_replay_events.py`](../../../../../../scripts/eval/build_replay_events.py)
- [`src/daytrade_it/application/replay/day_replay.py`](../../../../../../src/daytrade_it/application/replay/day_replay.py)
