# daytrade-it 가이드

[← README로 돌아가기](../README.md) · [English](guide.en.md)

## 목차

- [전체 설치](#전체-설치)
- [아키텍처](#아키텍처)
- [디렉터리 구조](#디렉터리-구조)
- [환경 설정](#환경-설정)
- [테스트](#테스트)

## 전체 설치

Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker가 필요합니다.

```bash
git clone https://github.com/younghwan91/daytrade-it.git
cd daytrade-it

uv sync --extra dev
cp docker/.env.example docker/.env   # DB 비밀번호 입력
cp .env.example .env                 # 같은 비밀번호를 넣은 DB DSN, API 키 입력
set -a; . ./.env; set +a             # .env 는 자동으로 읽히지 않는다

docker compose -f docker/docker-compose.yml up -d   # TimescaleDB / Redis
uv run alembic upgrade head
uv run uvicorn daytrade_it.interfaces.api.main:app --reload   # /docs 에서 Swagger UI 확인
```

`gptq` CLI는 이전 시스템의 골격이라 안내 문구만 출력하고 조회나 주문은 하지 않습니다.

## 아키텍처

```
src/daytrade_it/
├── domain/          # 엔티티, 값 객체, 서비스 (RiskGate, RiskManager, 비용, 호가)
├── application/     # 커맨드/쿼리/핸들러, 시그널, 트레이딩, 리플레이, 뉴스
├── infrastructure/  # 외부 연동 (Toss, DART, Anthropic, quant-airflow DB), 브로커, 영속성
├── interfaces/      # api (FastAPI), cli (Typer), mcp
└── shared/          # 설정, 로깅, 에러
```

모든 진입 주문은 브로커에 도달하기 전 `RiskManager.validate_trade()`를 통과해야 한다. 청산과 불타기(기본 꺼짐)는 거치지 않는다(매매를 정지한 동안에도 청산은 해야 한다). 매수 시 리스크 게이트는 최근 7일간 해당 종목의 중대 공시를 확인하며, 데이터 파일이 없거나 오래된 경우 통과시키지 않고 진입을 거부한다.

유래: 미국 주식 시스템이었던 `gpt-quant-v2`(삭제됨)를 한국 주식 시스템으로 재개발했다.

## 디렉터리 구조

```
├── scripts/
│   ├── news_signal_daemon.sh    크론 런처 (env 적재, 15:30 까지 재시작 루프)
│   ├── news_signal_poller.py    라이브 진입점: 뉴스 폴링 → 판정 → 신호 → 주문·청산
│   ├── preopen_check.sh         08:45 장 전 점검 (읽기 전용)
│   ├── eval/                    전진 게이트, 리플레이 정합, 비용, 연구 측정기
│   └── research/                nightly 스모크, 데이터셋 빌드
├── src/daytrade_it/
│   ├── domain/                  엔티티, 값 객체, 서비스 (krx-quant-core 재수출 포함)
│   ├── application/             signals, news, trading(AutoTrader), replay, research
│   ├── infrastructure/          brokers(키움·종이·시뮬), external(Anthropic·Toss·kr_quant), persistence
│   ├── interfaces/              mcp(execute_trade 주문 게이트), api, cli
│   └── shared/                  설정, 로깅, 에러, 킬스위치
├── tests/                       unit(src·scripts 구조를 따름), integration, e2e(API 서버 필요)
├── deploy/crontab.simnode       운영 크론 정본
├── docs/                        research(색인·사전등록), adr, mcp, spikes
└── data/                        런타임 장부·판정·락 (git 제외)
```

## 환경 설정

설정은 `GPTQ_` 접두사 환경 변수(`shared/config/settings.py`, 중첩 구분자 `__`)와 라이브 poller가 직접 읽는 변수로 나눈다. 전체 목록은 `.env.example`과 [`ARCHITECTURE.md` §5.4](../ARCHITECTURE.md#54-환경-변수-이름만)에 있다.

| 변수 | 기본값 | 의미 |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | 뉴스 판정(`claude-haiku-5-5`) 키. poller 필수 |
| `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET` | — | 키움 REST 인증. poller 필수 |
| `GPTQ_KIWOOM_IS_MOCK` | `true` | 키움 모의 서버 사용. 실서버는 `false` |
| `GPTQ_DATABASE_URL` | 로컬 gptquant | 신호 저장 DB(asyncpg). poller 필수 |
| `KR_QUANT_DB` / `GPTQ_QUANT_AIRFLOW_DB_*` | — | 시세 DB(읽기 전용). poller 필수. `quant-airflow` 가 채운 DB 이며 위 Docker DB 와 다릅니다. 진입 검사는 `scalp-it` 이 만드는 `../scalp-it/data/dart.db` 도 읽습니다 |
| `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS` | `180` | Toss 폴링 간격(운영 데몬은 20) |
| `DAYTRADE_NEWS_PREFILTER` | 꺼짐 | 제목·종목 수 프리필터(운영 데몬은 켬) |

키움 앱 키/시크릿, DART 키, Anthropic 키, DB DSN 등 인증 정보는 환경 변수로만 주입하며 값이 채워진 `.env`는 절대 커밋하지 않는다. 키움 모의투자 플래그는 기본 활성화되어 있다.

매매 상한(종목당 1주, 동시 5종목, 하루 10회, 09:00:30–14:30 진입, 15:00 청산, 추격 +3% 거절)은 설정이 아니라 코드 상수다(`application/trading/auto_trader.py` `TradingLimits`, `application/signals/entry_filter.py`).

## 테스트

```bash
uv run pytest tests/unit tests/integration --no-cov -q
uv run ruff check src tests
```

`tests/integration/`의 일부 테스트는 `quant-airflow` DB 연결이 필요하며, DB가 없으면 자동으로 건너뛴다. `tests/e2e/`는 실행 중인 API 서버(`E2E_BASE_URL`, 기본 `http://localhost:8000`)가 필요하다.
