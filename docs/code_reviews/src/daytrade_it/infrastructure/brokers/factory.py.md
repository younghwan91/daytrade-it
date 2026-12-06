# `src/daytrade_it/infrastructure/brokers/factory.py`

> 기준 커밋 `a5f240c` · 191줄 · 계층: infrastructure · 실매매 경로: 아니오

## 역할
브로커 종류 문자열로 `BrokerInterface` 구현을 만드는 팩토리다(`factory.py:30-68`). `"paper"` 는 레거시 `PaperBroker`, `"kiwoom"` 은 `KiwoomBroker` 를 만들고, `"alpaca"`/`"ibkr"` 는 gpt-quant-v2 시절 분기로 항상 예외를 던진다(`:59-62`). 런타임(크론 데몬)은 이 팩토리를 쓰지 않는다. 데몬은 `KiwoomAPI`·`KiwoomBroker` 를 직접 만들고(`scripts/news_signal_poller.py:669-674`), 종이 모드는 `CorePaperBroker` 로 감싼다(`:742`). 호출처는 테스트 `tests/unit/shared/test_settings.py:60-72` 뿐이다(Grep `create_broker`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `BrokerFactoryError` | Exception | — | 지원하지 않는 종류·자격 누락(`:24-27`) |
| `create_broker` | 함수 | `(broker_type: str, config: Settings \| None = None, **kwargs) -> BrokerInterface` | 소문자로 바꿔 분기(`:30-68`) |
| `_create_paper_broker` | 함수(비공개) | `(settings=None, **kwargs) -> PaperBroker` | `initial_cash`·`slippage_pct`·`commission_per_share`·`min_commission` 를 `CostModelConfig` 로 매핑(`:71-129`) |
| `_create_kiwoom_broker` | 함수(비공개) | `(settings=None, **kwargs) -> KiwoomBroker` | `api` 주입 또는 `app_key/app_secret/account_no/is_mock` 로 `KiwoomAPI` 생성(`:132-191`) |

## 데이터 흐름
- **입력**: `broker_type` 문자열, `Settings.broker`(`shared/config/settings.py` `BrokerSettings`: `kiwoom_app_key`/`kiwoom_app_secret`(SecretStr), `kiwoom_account_no`, `kiwoom_is_mock` 기본 True(`settings.py:478-495`), `paper_initial_cash` 등), kwargs 덮어쓰기.
- **처리**: paper → 설정/덮어쓰기 값을 Decimal 로 변환 → `PaperBrokerConfig` → `PaperBroker(config, settings)`(`:95-129`). kiwoom → `api` 가 없으면 자격을 settings 에서 채우고(`:168-177`) 없으면 `BrokerFactoryError`(`:179-183`) → `kiwoom_client.KiwoomAPI` 지연 임포트·생성(`:187-189`) → `KiwoomBroker(api, account_no)`(`:191`).
- **출력/부작용**: 브로커 객체 반환. 네트워크 호출은 없다(`connect()` 는 호출자 몫).
- **외부 의존**: env `GPTQ_KIWOOM_APP_KEY`/`GPTQ_KIWOOM_APP_SECRET`/`GPTQ_KIWOOM_ACCOUNT_NO`/`GPTQ_KIWOOM_IS_MOCK`(settings 경유, `:138-144`), `kiwoom-client`, `domain.services.cost_model.CostModelConfig`.

## 상태·동시성
없음.

## 에러 처리
`BrokerFactoryError` 를 미지원 종류(`:59-68`)와 키움 자격 누락(`:179-183`)에 던진다. 나머지 kwargs 는 검증하지 않고 버린다(paper 는 `PaperBroker` 에 넘기지 않고, kiwoom 은 남은 kwargs 를 무시한다).

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Medium | `factory.py:166,176-177,189` | `settings` 없이 `app_key`/`app_secret` 만 kwargs 로 주면 `is_mock` 이 None 으로 남고 `bool(None) == False` 라 **실서버** `KiwoomAPI` 가 만들어진다. `BrokerSettings.kiwoom_is_mock` 은 "env 가 없으면 실자본을 노리지 않게" 기본 True 인데(`settings.py:490-495`), 이 경로는 그 안전 기본값과 반대다. 데몬도 미설정 시 mock 으로 간다(`news_signal_poller.py:672`). 런타임 미사용이라 현재 영향은 없다. | `is_mock` 이 None 이면 True 로 둔다. |
| 2 | Low | `factory.py:138-144` vs `scripts/news_signal_poller.py:670-672` | 키움 자격 env 이름이 두 벌이다. 팩토리는 settings(`GPTQ_KIWOOM_APP_KEY` 등)를, 데몬은 `KIWOOM_APP_KEY`/`KIWOOM_APP_SECRET` 를 직접 읽는다. 둘 중 하나만 설정되면 경로마다 동작이 갈린다. | 데몬도 settings 를 쓰거나, 팩토리를 제거한다. |
| 3 | Low | `factory.py:59-62,71-129` | 레거시 분기(`alpaca`/`ibkr`)와 런타임 미사용 `PaperBroker` 생성만 남았다. 실제 쓰는 `CorePaperBroker`·`SimBroker` 는 만들지 못한다. | 쓰지 않으면 삭제하고, 남길 거면 실사용 구현을 반영한다. |
| 4 | Low | `factory.py:95-98,121-122` | `commission_per_share`(미국식 주당 수수료) kwarg 를 비율 `commission_rate` 로 해석한다. docstring 에 적혀 있으나(`:92-94`) 이름과 의미가 다르다. | 이름을 `commission_rate` 로 바꾼다. |
| 5 | Low | `factory.py:30-33` | 알 수 없는 kwargs 를 조용히 버린다(오타가 기본값으로 이어진다). | 남은 kwargs 가 있으면 `BrokerFactoryError`. |

## 테스트
`tests/unit/shared/test_settings.py:60-72` — 설정 기반 `create_broker` 호출(키움 mock 플래그 관련, 상세 미확인). `tests/unit/infrastructure/test_paper_broker.py` 는 `PaperBroker` 를 직접 만든다.
비어 있는 시나리오: `settings=None` + kwargs 자격일 때 `is_mock` 기본, 미지원 타입 예외, `api` 주입 경로.

## 관련
- `src/daytrade_it/infrastructure/brokers/kiwoom_broker.py`, `paper_broker.py`
- `src/daytrade_it/shared/config/settings.py`(`BrokerSettings`)
- `scripts/news_signal_poller.py`(실제 배선)
