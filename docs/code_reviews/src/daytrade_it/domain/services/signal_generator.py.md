# `src/daytrade_it/domain/services/signal_generator.py`

> 기준 커밋 `a5f240c` · 382줄 · 계층: domain · 실매매 경로: 예

## 역할
뉴스 감성·ML 예측에서 매매 신호를 만들고 여러 신호를 COMPOSITE 신호로 합치는 도메인 서비스다(`signal_generator.py:60-376`).
`combine_signals` 는 NEWS 신호만으로는 신호를 내지 않도록 비감성 출처(ML/TECHNICAL/FUNDAMENTAL)를 요구한다(`:249-253`).
라이브 경로: `scripts/news_signal_poller.py:683`(`SignalConfig(min_confidence=0.0)`) → `application/signals/news_entry.py:76-85` 가
`generate_from_news` 결과와 추격 금지 TECHNICAL 신호(`application/signals/entry_filter.py:162-175`)를 `combine_signals` 로 합친다. 리플레이도 같은 설정이다(`application/replay/day_replay.py:297`).
즉 라이브의 "비감성 확인" 은 독립 신호가 아니라 "이미 X% 이상 오르지 않았음" 이라는 음(−)의 필터다(설계 의도이며 결함으로 적지 않는다).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `SignalConfig` | frozen dataclass | `min_confidence=0.5, signal_validity_hours=24, sentiment_weight=0.4, ml_weight=0.4, technical_weight=0.2` | `:41-57` |
| `SignalGenerator.generate_from_news` | 메서드 | `(article, sentiment) -> TradingSignal \| None` | NEWS 구성요소 신호(`:75-153`) |
| `SignalGenerator.generate_from_ml_prediction` | 메서드 | `(prediction: dict) -> TradingSignal \| None` | ML 신호(`:155-221`) |
| `SignalGenerator.combine_signals` | 메서드 | `(signals) -> TradingSignal \| None` | 합의 방향·평균 확신도 COMPOSITE(`:223-333`) |

## 데이터 흐름
- **입력**: `news_entry.py:76-78` — 종목 하나로 좁힌 `NewsArticle` 사본과 `Sentiment`(라벨은 `score > 0.15` 면 BULLISH, `infrastructure/external/anthropic_client.py:95,146-151`).
- **처리**: `generate_from_news`: 확신도 문턱(`:102`, 라이브 0) → 중립 제외(`:106`) → 종목 존재(`:110`) → 방향(`:114`) → 확신도 = 0.7×confidence + 0.3×|score|(`:117-120`, `:353`)
  → 예측 수익 `|score|×8`, 낙폭 `−|score|×4`(`:127-128`) → `TradingSignal`(`:135-153`).
  `combine_signals`: 비감성 출처 확인(`:251-253`) → 단일이면 그대로(`:255-256`) → 종목 동일(`:259-261`) → 방향별 확신도 합(`:264-276`) → 정렬 신호 평균 확신도(`:285-286`) → 예측값 가중평균(`:289-302`) → COMPOSITE(`:317-333`).
- **출력/부작용**: `TradingSignal` 반환. 부작용 없음. `expires_at` 은 `datetime.now(UTC)+24h` 지만 `news_entry.py:89` 가 세션 마감으로 덮어쓴다.
- **외부 의존**: `entities`(`NewsArticle`, `TradingSignal`, …), `value_objects`(`Confidence`, `Sentiment`, `Ticker`).

## 상태·동시성
무상태(설정만 보유).

## 에러 처리
`generate_from_ml_prediction` 은 `ValueError`·`KeyError` 만 잡아 None(`:183-188`). 나머지 경로는 `TradingSignal`/`Confidence` 의 `ValidationError` 를 그대로 전파한다.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:125-133` | 예측 수익(`|score|×8`, "Up to 8%")과 예측 낙폭(`−|score|×4`)이 근거 없는 고정 배수다. 이 값이 COMPOSITE 신호에 그대로 실리고(`:289-302`, TECHNICAL 신호는 값이 없음), `RiskManager` 의 손익비 검사(`risk_manager.py:285-297`)가 항상 2.0 으로 통과하며, MCP 도구가 사용자에게 수치로 노출한다(`interfaces/mcp/tools.py:611,750-755`). 측정되지 않은 수치가 실측처럼 보인다(레포 방침 "고정 상수 지양"과도 어긋난다). | 예측값을 None 으로 두고, 실측 모델이 생기기 전까지 손익비 검사를 끈다. |
| 2 | Low | `:41-57`, `:284-286` | `sentiment_weight`·`ml_weight`·`technical_weight` 를 어디서도 쓰지 않는다. `combine_signals` 는 출처 가중치 없이 단순 평균한다(docstring `:229` "confidence-weighted averaging" 과도 다르다). 테스트는 필드가 존재하는지만 본다(`tests/unit/domain/test_signal_generator.py:149-156`). | 미사용 필드를 지우거나 실제로 적용한다. |
| 3 | Low | `:131-133` | 낙폭이 0 이면 `risk_reward = Decimal("0")` 을 넣는데 `TradingSignal.risk_reward_ratio` 는 `gt=0` 이라 `ValidationError` 가 난다(`entities/signal.py:53`). BULLISH/BEARISH 라벨이면서 score 0 인 감성(`value_objects/sentiment.py` 가 허용)에서 발생한다. 라이브는 `score > 0.15` 만 BULLISH 라 도달하지 않는다. | 0 대신 None 을 넣는다. |
| 4 | Low | `:293`, `:300`, `:306`, `:212-213` | `if s.predicted_return` 처럼 진릿값으로 None 을 걸러 `Decimal("0")` 도 빠진다. ML 경로도 0 을 None 으로 바꾼다. | `is not None` 으로 비교한다. |
| 5 | Low | `:274-276` | BUY·SELL 확신도 합이 같으면 SELL 로 정한다. 라이브는 BUY 만 있어 영향 없다. | 동률이면 None 을 돌려준다. |
| 6 | Low | `:183-188`, `:210` | `direction` 이 문자열이 아니면 `.upper()` 의 `AttributeError` 가 잡히지 않는다. 확신도가 1 초과면 `Confidence(...)` 가 try 밖에서 `ValidationError` 를 낸다. 함수 계약("None otherwise")과 다르다. 이 메서드는 런타임 호출자가 없다(검색 0건). | 검증을 try 안으로 옮긴다. |

## 테스트
`tests/unit/domain/test_signal_generator.py`(9건: NEWS 구성요소 표시, NEWS 단독 거부, NEWS+ML/TECHNICAL 결합, 단일 ML 통과, 빈 목록).
간접: `tests/unit/application/signals/test_news_entry.py`, `tests/unit/scripts/test_news_signal_poller.py`, `tests/unit/application/replay/test_day_replay.py`.
비어 있는 시나리오: 예측값 고정 배수, 종목 불일치, 방향 충돌·동률, ML 입력 오류.

## 관련
- [risk_manager.py](risk_manager.py.md), [../entities/signal.py](../entities/signal.py.md), [../value_objects/sentiment.py](../value_objects/sentiment.py.md)
- [../../../../../../src/daytrade_it/application/signals/news_entry.py](../../../../../../src/daytrade_it/application/signals/news_entry.py)
- [../../../../../../src/daytrade_it/application/signals/entry_filter.py](../../../../../../src/daytrade_it/application/signals/entry_filter.py)
