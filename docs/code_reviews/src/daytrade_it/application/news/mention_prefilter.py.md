# `src/daytrade_it/application/news/mention_prefilter.py`

> 기준 커밋 `a5f240c` · 268줄 · 계층: application · 실매매 경로: 간접

## 역할
Claude 판정 전에 판정할 가치가 없는 (기사, 종목) 쌍을 버리는 결정적 필터다. 제목의 시황·표 머리표(roundup), 기사에 태그된 종목 수(fan-out > 11), 다종목 기사 제목의 지수명(index)을 본다. 본문은 보지 않는다(라이브와 백테스트의 본문이 달라서, `:56-60`). 기본값은 꺼짐이고(`:107`) `DAYTRADE_NEWS_PREFILTER` 로 켠다. 데몬 래퍼가 켜 둔다(`scripts/news_signal_daemon.sh:57`). 판정 비용을 줄일 뿐 매수 결정 자체에는 관여하지 않지만, 버린 쌍은 신호가 될 수 없으므로 실매매 경로에 간접적으로 걸린다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ROUNDUP_TAGS`, `DATED_ROUNDUP_RE`, `BRACKET_RE` | 상수 | | 머리표 집합·정규식 (`:77-101`) |
| `PREFILTER_ENABLED`, `FANOUT_MAX`, `INDEX_TOKENS`, `INDEX_FANOUT_MIN` | 상수 | `False`, `11`, `{"코스피","코스닥"}`, `5` | 기본값 |
| `prefilter_enabled` | 함수 | `(override: bool\|None=None) -> bool` | override → env → 기본 (`:178-189`) |
| `fanout_max` | 함수 | `(override: int\|None=None) -> int` | 같은 우선순위, env 가 정수 아니면 기본 (`:160-175`) |
| `index_fanout_min` | 함수 | `(override: int\|None=None) -> int` | 같은 우선순위 (`:131-146`) |
| `roundup_tag` | 함수 | `(title) -> str\|None` | 머리표 (`:192-204`) |
| `index_token` | 함수 | `(title, related_count, floor) -> str\|None` | 지수명 (`:149-157`) |
| `skip_reason` | 함수 | `(title, related_count, *, enabled, max_codes, index_min_codes) -> str\|None` | `"roundup:<tag>"`/`"fanout:<n>"`/`"index:<tok>:<n>"` (`:207-234`) |
| `should_judge` | 함수 | `(name, code, title, body, related_count=None, ...) -> bool` | `skip_reason is None` (`:237-268`) |

## 데이터 흐름
- **입력**: `skip_reason` ← `scripts/news_signal_poller.py:318`, `related_count=len(article.tickers)`. `should_judge` 는 레포 src·scripts 에서 호출자가 없고 테스트만 부른다(`tests/unit/application/news/test_mention_prefilter.py`). 환경 변수 `DAYTRADE_NEWS_PREFILTER`, `DAYTRADE_NEWS_PREFILTER_MAX_CODES`, `DAYTRADE_NEWS_PREFILTER_INDEX_MIN_CODES`.
- **처리**: 스위치 확인 → 머리표 → fan-out → 지수명 순(`:223-234`).
- **출력/부작용**: 사유 문자열 또는 None. I/O 없음(env 읽기만).
- **외부 의존**: `os.environ`, `re`.

## 상태·동시성
없음. 호출마다 env 를 다시 읽는다.

## 에러 처리
env 정수 파싱 실패는 기본값으로(`:141-145`, `:170-174`). 그 밖의 예외 없음.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `mention_prefilter.py:17-20`, `:250-252`; `scripts/news_signal_poller.py:318`; `infrastructure/external/toss_news_client.py:82-90` | 문서는 라이브 fan-out 을 상세 응답의 `companyCodes` 길이라고 하지만, 폴러는 목록 응답에서 만든 `article.tickers` 길이를 넘긴다. 이 목록은 `Ticker` 검증에 실패한 코드를 버린 뒤의 것이라 원래 태그 수보다 작을 수 있다. 측정(97,721쌍)과 같은 기준인지 미확인. | 실제로 넘기는 값을 문서에 맞추거나, 상세 응답의 `companyCodes` 길이를 넘긴다. |
| 2 | Low | `mention_prefilter.py:105-106`, `:66-67` | "라이브·스윕 그림자·배치 판정이 같은 스위치를 읽는다"고 하지만 지금 이 모듈을 import 하는 곳은 폴러 하나다. kr_quant 일자 리플레이 이벤트 생성(`scripts/eval/build_replay_events.py`)은 필터를 적용하지 않고 판정한다(아카이브 일자는 `v2=None` 행이 빠져 자연히 같아진다, `replay/events.py:89`). | 문서를 현재 호출자에 맞게 고치거나 kr_quant 경로에도 `skip_reason` 을 적용한다. |

## 테스트
- `tests/unit/application/news/test_mention_prefilter.py`(50건): 머리표·날짜형 머리표, 전각 괄호, None, 스위치 우선순위, fan-out·지수 규칙 경계, 사유 문자열, `should_judge`/`skip_reason` 일치.
- 비어 있는 시나리오: 폴러가 넘기는 `related_count` 가 무엇인지에 대한 통합 테스트 없음.

## 관련
- [`scripts/news_signal_poller.py`](../../../../../../scripts/news_signal_poller.py)
- [`scripts/news_signal_daemon.sh`](../../../../../../scripts/news_signal_daemon.sh)
- `.superpowers/sdd/2026-09-16-bayes-stages/prefilter-report.md`(문서에서 인용, 존재 미확인)
