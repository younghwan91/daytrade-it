# `src/daytrade_it/application/ml/feature_engineer.py`

> 기준 커밋 `a5f240c` · 617줄 · 계층: application · 실매매 경로: 아니오

## 역할
뉴스 기사·감성·가격 봉에서 XGBoost 입력 특성을 만들고 `StandardScaler` 로 스케일링하는 클래스다(`feature_engineer.py:131-617`).
gpt-quant-v2 유래로, 시장 시간(`:21-22`)과 키워드(`:36-80`)만 KRX 용으로 바꿨다. 런타임 호출자는
`application/handlers/signal_generation.py:99,107` 의 생성자 인자뿐인데, 그 핸들러는 존재하지 않는 `extract_features` 를 await 한다
(`signal_generation.py:352`) — 이 클래스에는 그런 메서드가 없다. `handlers/__init__.py:20-37` 주석대로 그 핸들러는 import 단계부터 깨져 있다.
결과적으로 실매매·연구 경로에서 쓰이지 않는다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `MARKET_OPEN`, `MARKET_CLOSE` | 상수 | `time(9,0)`, `time(15,30)` | 특성 계산용 KRX 정규장 경계(`:21-22`) |
| `DEFAULT_KEYWORDS` | 상수 | `list[str]` 36개 | 한국어 키워드 카운트 특성(`:36-80`) |
| `NewsArticleProtocol` | Protocol | `title, content, published_at` | `:83-88` |
| `SentimentAnalysisProtocol` | Protocol | `sentiment_score, confidence` | `:91-95` |
| `PriceBar` | dataclass | OHLCV + `from_dict` | `:98-128` |
| `FeatureEngineer.extract_news_features` | 메서드 | `(article, sentiment) -> dict[str,float]` | 길이·감성·시각·키워드 특성(`:150-199`) |
| `FeatureEngineer.extract_price_features` | 메서드 | `(bars, window=20) -> dict` | 수익률·변동성·거래량비·RSI·MA 거리(`:201-252`) |
| `combine_features` | 메서드 | `(news, price) -> DataFrame` | 1행 DataFrame(`:254-269`) |
| `prepare_training_data` | 메서드 | `(articles, prices, window) -> DataFrame` | 기사별 특성 행렬 + 결측 처리(`:271-312`) |
| `fit_scaler` / `transform` / `fit_transform` | 메서드 | DataFrame 입출력 | 스케일러 학습·적용(`:314-367`) |

## 데이터 흐름
- **입력**: 테스트(`tests/unit/application/ml/test_feature_engineer.py`)와 `trainer.py:227-228`, `predictor.py:152,170-172`. 기사 시각은 `datetime`
  (시간대 가정 없음), 봉은 `PriceBar` 리스트(오래된 것부터, `:209`), `prices` 는 `dict[datetime, list[PriceBar]]`.
- **처리**: `prepare_training_data`(`:292-302`) → `extract_news_features`(`:150`) → `_find_price_bars`(`:525`) → `extract_price_features`(`:201`)
  → `_handle_missing_data`(`:586`, 열 중앙값 채움 → 0 → ±inf→0).
- **출력/부작용**: DataFrame·dict 반환. `self.feature_names`·`self._is_fitted`·`self.scaler` 를 갱신한다(`:310,326-328,364-366`). 파일·DB·네트워크 없음.
- **외부 의존**: `numpy`, `pandas`, `sklearn.preprocessing.StandardScaler`.

## 상태·동시성
`scaler`·`feature_names`·`_is_fitted` 가 가변 인스턴스 상태다. `prepare_training_data` 가 `feature_names` 를 덮어써(`:310`) 이미 fit 된 스케일러의
열 순서와 어긋날 수 있다. 락 없음, 스레드 안전하지 않다.

## 에러 처리
`transform` 은 미학습 시 `ValueError`(`:340-341`). 나머지는 데이터 부족 시 중립값(0.0, 1.0, RSI 50)을 돌려주며 예외를 던지지 않는다
(`:394-401`, `:442-449`, `:464-465`, `:496-503`). `np.errstate` 로 로그 0 나눗셈 경고를 숨긴다(`:423-425`).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `:183-189`, `:378-382` | 시간대 없는 `published_at` 을 UTC 로 간주하고(`:185`), 시간대 있는 값도 KST 로 바꾸지 않은 채 `.hour`·`.time()` 을 읽는다. UTC 09:00(=KST 18:00) 기사가 `time_since_market_open=0` 이 된다. 테스트가 이 동작을 고정한다(`tests/unit/application/ml/test_feature_engineer.py:84-94`, `tzinfo=UTC` 로 0.0 기대). | 비교 전에 `astimezone(ZoneInfo("Asia/Seoul"))` 로 바꾸고 naive 는 KST 로 해석한다(레포 관례: `minute_bars.ts` 는 naive KST). 테스트를 KST 기준으로 고친다. |
| 2 | Medium | `:562-564` | 기사 이전 가격 키가 없으면 가장 이른 키(기사 **이후**)의 봉을 쓴다. 학습 특성에 미래 가격이 들어간다(룩어헤드). | 이전 데이터가 없으면 빈 리스트(→ 기본값)를 돌려준다. |
| 3 | Medium | `:545-560` | 비교는 정규화(`_normalize_timestamp`, naive=UTC 가정)로 하지만 정렬(`:552`)은 원본 키로 한다. naive·aware 키가 섞이면 `sorted` 가 `TypeError` 를 낸다. 또 naive KST 키는 UTC 로 오인돼 9시간 어긋난다. 정확 일치 검사(`:548`)는 정규화 전 값으로 한다. | 키를 한 번 정규화한 뒤 `bisect` 로 찾는다. 시간대 규약을 KST 하나로 고정한다. |
| 4 | Low | `:603-609` | 결측을 전체 학습 행렬의 열 중앙값으로 채운다. 시계열 CV(`trainer.py:335`)에서 테스트 구간 정보가 학습 구간 특성에 섞인다. | 결측 대치를 fold 안에서 학습 구간 통계로만 한다. |
| 5 | Low | `:468-484` | RSI 를 Wilder 평활 없이 마지막 14개 단순 평균으로 계산한다. 이름(`rsi_14`)과 일반적 정의가 다르다. | 의도면 docstring 에 명시하고, 아니면 Wilder 평활로 바꾼다. |
| 6 | Low | `:238` | `return_20m` 은 봉이 20개 미만이면 `n_bars-1` 기간 수익률이 된다. 이름과 실제 기간이 달라 특성 의미가 샘플마다 바뀐다. | 부족하면 0.0(다른 기간과 같은 규칙)을 돌려준다. |
| 7 | Low | `:310`, `:347` | `prepare_training_data` 가 `feature_names` 를 덮어쓴 뒤 `transform` 이 그 순서로 `reindex` 한다. 스케일러가 다른 열 집합으로 fit 됐으면 `scaler.transform` 이 열 수 불일치로 실패하거나 열이 섞인다. | `feature_names` 는 `fit_scaler` 에서만 갱신한다. |

## 테스트
`tests/unit/application/ml/test_feature_engineer.py`(8건): KRX 시장 시간 상수, 한국어 키워드, 키워드 카운트, `time_since_market_open`.
비어 있는 시나리오: `_find_price_bars` 룩어헤드·시간대 혼합, `extract_price_features` 경계(봉 1~2개), `_handle_missing_data`, `transform` 열 불일치, KST 기준 시각 특성.

## 관련
- [trainer.py](trainer.py.md), [predictor.py](predictor.py.md)
- [../../../../../../src/daytrade_it/application/handlers/signal_generation.py](../../../../../../src/daytrade_it/application/handlers/signal_generation.py)
- [../../../../../../src/daytrade_it/domain/services/krx_session.py](../../../../../../src/daytrade_it/domain/services/krx_session.py) — 운영 정규장 경계 정본
