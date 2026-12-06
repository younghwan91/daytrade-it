<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/wordmark-dark.svg">
  <img alt="daytrade-it" src="docs/images/brand/wordmark-light.svg" height="52">
</picture>

# daytrade-it

**코스피·코스닥 뉴스 데이트레이딩 시스템과, 그 전략에 실제 우위(edge)가 있는지 측정한 리서치 기록입니다.**

토스 뉴스와 DART 공시를 읽어 LLM(Anthropic Claude Haiku)으로 호재·악재를 판정하고, 키움 브로커 어댑터와 공시 기반 리스크 게이트로 주문을 검증합니다.

[![CI](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml/badge.svg)](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[가이드](docs/guide.md) · [리서치](docs/research/README.md) · [MCP 도구](docs/mcp/README.md) · [English](README.en.md)

</div>

> **상태 — 실매매 정지.** 2026-09-17 이후 실시간 진입이 중단되었습니다(킬 스위치 `data/live_STOP`).
> 현재 데몬은 판정 기록과 페이퍼 원장만 남깁니다.
> [`docs/research/`](docs/research/README.md)의 리서치 결과, 이 방식의 뉴스 매매는 **왕복 거래비용(약 36.7 bp)을 넘는 우위가 없음**이 확인되었습니다.
> 종료된 가설, 사전 등록(pre-registration), 포워드 게이트가 해당 문서에 정리되어 있습니다. 이 저장소는 수익 전략이 아닌 리서치 기록 및 레퍼런스 구현으로 참고하세요.

## 핵심 결과

모두 [`docs/research/README.md`](docs/research/README.md)에 있는 실측입니다. 부정적 결과도 그대로 적었습니다.

- **결론: 왕복 비용(36.7 bp)을 넘는 우위 없음.** 선정·진입 시점·청산·지연·순위·불타기 가설이 모두 한 번 이상 닫혔습니다.
- **전진 게이트 7개 중 3개만 통과, `promote=false`.** 거래당 평균 +38.8 bp 는 상위 1건(+3,022 bp)이 만든 값이고, 상위 1% 제외 시 −16.4 bp, Deflated Sharpe 0.005 입니다(55거래, 2026-10-05).
- **순위는 맞히지만 돈이 되지 않습니다.** 1단계 확인 구간 IC 0.132(t=8.3)였으나 경제 곡선은 전 구간 음수였습니다. 사전등록한 2·3단계 진입·청산 시점은 증거월에서 기준선을 못 이겼습니다 ([결과](docs/research/2026-10-05-stage23-result.md)).
- **에이전트 루프 약 1,000 구조 탐색(autoresearch)도 기각.** 순수익 −2.4 bp, 알파는 상위 1.4% 거래·한 종목에 몰렸습니다 ([문서](docs/research/2026-10-24-autoresearch.md)).
- **견고한 비뉴스 사실 하나:** 11년간 오버나이트 +25.7 bp/일, 일중 −28.6 bp/일. 15:00 청산 보유는 이 역풍을 매일 먹습니다.

## 바로 해 보기 (키·DB 없이)

```bash
git clone https://github.com/younghwan91/daytrade-it.git && cd daytrade-it && uv sync --extra dev
uv run python scripts/demo_cost_wall.py 10000   # 가격 변동 0 인 1주 왕복의 비용(bp): 비용의 벽을 직접 확인
uv run pytest tests/unit --no-cov -q            # 단위 테스트 771건, 약 10초
```

2026-11-26 확인: 코스피 33.0 bp, 코스닥 53.0 bp(1만원 기준; 모델 기본값. 위의 36.7 bp 는 실제 체결 평균).

## 전체 설치

Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker가 필요합니다.

```bash
git clone https://github.com/younghwan91/daytrade-it.git
cd daytrade-it

uv sync --extra dev
cp .env.example .env        # 본인 DB DSN 및 API 키 입력

docker compose -f docker/docker-compose.yml up -d   # TimescaleDB / Redis
uv run alembic upgrade head
uv run uvicorn daytrade_it.interfaces.api.main:app --reload   # /docs 에서 Swagger UI 확인
```

```bash
uv run gptq analyze 005930          # 6자리 KRX 종목코드
uv run gptq signals --min-confidence 0.7
uv run gptq trade --paper
```

## 구성 요소

| 영역 | 역할 |
|---|---|
| **리스크 게이트** (`domain/services/risk_gate.py`) | DART 공시(상장폐지, 매매거래정지, 감사의견거절, 횡령 등)를 분류해 시그널과 무관하게 진입을 차단하거나 강제 청산합니다. 뉴스 감성만으로는 진입 차단만 가능하며 강제 청산은 불가합니다. |
| **뉴스 판정** (`infrastructure/external/`) | 토스 및 DART 폴러와 프롬프트 캐싱을 적용한 Anthropic 뉴스 판정 클라이언트입니다. |
| **시그널 및 매매** (`application/`, `scripts/news_signal_poller.py`) | 판정을 진입·청산으로 변환합니다(1주 지정가 주문, 가격 밴드, 일일/종목별 상한, 페이퍼 모드). |
| **브로커** (`infrastructure/brokers/`) | 키움 지정가 주문 및 페이퍼/시뮬레이션 브로커입니다. 시장가 주문 코드는 미검증 상태라 거부합니다. |
| **백테스트 / 리플레이** | 한국 시장 비용 모델로 과거 봉 데이터 위에서 라이브 매매 코드를 재현합니다(지정 호스트에서만 실행 — `krx-quant-core` 가드). |
| **리서치** (`scripts/eval/`, `docs/research/`) | 측정 스크립트, 사전 등록(`docs/research/frozen/`), 판정 문서입니다. |
| **인터페이스** | `gptq` CLI, FastAPI 앱, AI 에이전트용 MCP 서버(`docs/mcp/README.md`)입니다. |

FastAPI·`gptq` CLI·websocket·Redis messaging·ML 모듈은 이전 미국 시스템에서 물려받은 골격이라 라이브 매매 경로에 쓰이지 않습니다. 실제 흐름은 [`ARCHITECTURE.md`](ARCHITECTURE.md)에 정리했습니다.

시장 공통 로직(호가 단위, 비용 모델, 공시 리스크 게이트, 키움 상수)은 [`krx-quant-core`](https://github.com/younghwan91/krx-quant-core)에 있으며, 이 레포의 `risk_gate.py`, `cost_model.py`, `tick_size.py`는 얇은 재수출(re-export) 래퍼입니다.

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
│   ├── interfaces/              mcp(execute_trade 주문 게이트), api, cli, websocket
│   └── shared/                  설정, 로깅, 에러, 킬스위치
├── tests/                       unit(src·scripts 구조를 따름), integration, e2e(API 서버 필요)
├── deploy/crontab.simnode       운영 크론 정본
├── docs/                        research(색인·사전등록), adr, mcp, spikes
└── data/                        런타임 장부·판정·락 (git 제외)
```

## 핵심 설정

설정은 `GPTQ_` 접두사 환경 변수(`shared/config/settings.py`, 중첩 구분자 `__`)와 라이브 poller 가 직접 읽는 변수로 나뉩니다. 전체 목록은 [`ARCHITECTURE.md` §5.4](ARCHITECTURE.md#54-환경-변수-이름만)에 있습니다.

| 변수 | 기본값 | 의미 |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | 뉴스 판정(`claude-haiku-5-5`) 키. poller 필수 |
| `KIWOOM_APP_KEY`, `KIWOOM_APP_SECRET` | — | 키움 REST 인증. poller 필수 |
| `GPTQ_KIWOOM_IS_MOCK` | `true` | 키움 모의 서버 사용. 실서버는 `false` |
| `GPTQ_DATABASE_URL` | 로컬 gptquant | 신호 저장 DB(asyncpg). poller 필수 |
| `KR_QUANT_DB` / `GPTQ_QUANT_AIRFLOW_DB_*` | — | 시세 DB(quant-airflow, 읽기 전용) |
| `GPTQ_KRX_NEWS_TOSS_POLL_INTERVAL_SECONDS` | `180` | Toss 폴링 간격(운영 데몬은 20) |
| `DAYTRADE_NEWS_PREFILTER` | 꺼짐 | 제목·종목 수 프리필터(운영 데몬은 켬) |

매매 상한(종목당 1주, 동시 5종목, 하루 10회, 09:00:30–14:30 진입, 15:00 청산, 추격 +3% 거절)은 설정이 아니라 코드 상수입니다(`application/trading/auto_trader.py` `TradingLimits`, `application/signals/entry_filter.py`).

## 문서

| 문서 | 내용 |
|---|---|
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 런타임 데이터 흐름, 계층·호출 그래프, 외부 API·DB·파일·환경 변수 명세 |
| [`AGENTS.md`](AGENTS.md) | 이 레포에서 작업하는 사람·코딩 에이전트용 규칙과 금지 사항 (`CLAUDE.md` 는 심링크) |
| [`AUDIT_MASTER.md`](AUDIT_MASTER.md) | 정적 코드 감사 결과와 패치 로드맵 |
| [`ROADMAP.md`](ROADMAP.md) | 남은 감사 항목의 우선순위(P1~P3), 구조 개선 방향, 실매매 재개 등 가드레일 |
| [프로젝트 가이드](docs/guide.md) | 아키텍처, 환경 설정, 테스트 실행 방법 |
| [`docs/research/README.md`](docs/research/README.md) | 리서치 인덱스, 포워드 게이트, 종료된 가설 |
| [`docs/adr/`](docs/adr/README.md) | 아키텍처 결정 기록(ADR) |
| [`docs/mcp/README.md`](docs/mcp/README.md) | MCP 도구 안내 |
| [`PLAN.md`](PLAN.md) | 초기 마이그레이션 계획 (이력용; 최신 상태와 다를 수 있음) |

## 형제 레포지토리

| 레포 | 역할 |
|---|---|
| [`krx-news-client`](https://github.com/younghwan91/krx-news-client) | 토스·DART 뉴스 수집 클라이언트 라이브러리 |
| [`kiwoom-client`](https://github.com/younghwan91/kiwoom-client) | 키움증권 REST API 클라이언트 |
| [`krx-quant-core`](https://github.com/younghwan91/krx-quant-core) | KRX 시장 규칙, 비용 모델, 리스크 게이트, 실행 상수 |
| [`quant-airflow`](https://github.com/younghwan91/quant-airflow) | TimescaleDB 배치 적재 파이프라인 (여기서 읽기 전용 조회) |
| [`swing-it`](https://github.com/younghwan91/swing-it) | 코스피·코스닥 스윙 리서치 (실매매 없음) |

## 같은 저자의 도구

| 레포 | 한 줄 |
|---|---|
| [`kiwoom-client`](https://github.com/younghwan91/kiwoom-client) | 키움증권 REST API 파이썬 클라이언트 |
| [`fin-checkup`](https://github.com/younghwan91/fin-checkup) | DART 공시로 상장사 재무를 신호등으로 보여 주는 MCP 서버 |
| [`scalp-it`](https://github.com/younghwan91/scalp-it) | 같은 계좌를 쓰는 스캘핑 리서치·실행 레포 |

## 라이선스

MIT — [LICENSE](LICENSE) 참고.
