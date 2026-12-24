<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/wordmark-dark.svg">
  <img alt="daytrade-it" src="docs/images/brand/wordmark-light.svg" width="216" height="52">
</picture>

# daytrade-it

**코스피·코스닥 뉴스 데이트레이딩 시스템이자, 실제 우위(edge)를 검증한 리서치 기록**

토스 뉴스와 DART 공시를 Anthropic Claude Haiku로 판정하고, 공시 리스크 게이트와 키움 브로커 어댑터로 주문을 검증합니다.

[![CI](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml/badge.svg)](https://github.com/younghwan91/daytrade-it/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[가이드](docs/guide.md) · [리서치](docs/research/README.md) · [MCP 도구](docs/mcp/README.md) · [English](README.en.md)

</div>

> **상태 — 실매매 정지.** 2026-09-17부터 실시간 진입을 멈췄습니다(킬 스위치 `data/live_STOP`).
> 판정 기록과 페이퍼 원장만 남기던 뉴스 데몬도, 토스가 뉴스 API를 막아 2026-12-11부터 꺼 두었습니다.
> [`docs/research/`](docs/research/README.md)에 모은 측정 결과, 이 방식의 뉴스 매매는 **왕복 거래비용(약 36.7 bp)을 넘지 못합니다**.
> 종료된 가설과 사전 등록(pre-registration), 포워드 게이트 기록을 함께 공개합니다. 이 저장소는 수익 전략이 아니라 리서치 기록이자 레퍼런스 구현입니다.

## 핵심 결과

모두 [`docs/research/README.md`](docs/research/README.md)에 남긴 실측이며, 부정적 결과도 그대로 담았습니다.

- **결론 — 왕복 비용(36.7 bp)을 넘는 우위가 없습니다.** 선정·진입 시점·청산·지연 시간·순위·불타기 가설을 모두 한 번 이상 닫았습니다.
- **포워드 게이트 7개 중 3개만 통과 (`promote=false`).** 거래당 평균 +38.8 bp는 상위 1건(+3,022 bp)이 끌어올린 값입니다. 상위 1%를 빼면 −16.4 bp, Deflated Sharpe는 0.005입니다(55거래, 2026-10-05).
- **순위는 맞히지만 수익으로 이어지지 않습니다.** 1단계 확인 구간 IC는 0.132(t=8.3)였지만 손익 곡선은 전 구간 음수였습니다. 사전 등록한 2·3단계 진입·청산 시점도 기준선을 넘지 못했습니다 ([결과](docs/research/2026-10-05-stage23-result.md)).
- **에이전트 루프 약 1,000개 구조 탐색(autoresearch)도 기각했습니다.** 순수익은 −2.4 bp이고, 알파는 상위 1.4% 거래와 한 종목에 몰렸습니다 ([문서](docs/research/2026-10-24-autoresearch.md)).
- **11년간 변하지 않은 비뉴스 패턴:** 야간 수익률은 하루 +25.7 bp, 장중은 −28.6 bp입니다. 15:00 청산 전략은 매일 이 역풍을 맞고 출발합니다.

## 바로 해 보기 (키·DB 없이)

```bash
git clone https://github.com/younghwan91/daytrade-it.git && cd daytrade-it && uv sync --extra dev
uv run python scripts/demo_cost_wall.py 10000   # 가격 변동이 없는 1주 왕복 비용(bp) 확인
uv run pytest tests/unit --no-cov -q            # 키·DB 없이 도는 단위 테스트
```

1만 원 기준 모델 기본 왕복 비용은 코스피 33.0 bp, 코스닥 53.0 bp입니다(위 본문의 36.7 bp는 같은 모델을 측정 표본의 시장 비중, 코스피 81.7%로 가중한 값). DB·Docker를 포함한 전체 설치와 환경 설정은 [프로젝트 가이드](docs/guide.md#전체-설치)를 참고하세요.

## 구성 요소

| 영역 | 역할 |
|---|---|
| **리스크 게이트** (`domain/services/risk_gate.py`) | DART 공시(상장폐지, 매매거래정지, 감사의견거절, 횡령 등)를 분류해 시그널과 무관하게 진입을 막습니다. 보유 종목의 강제 청산 판정도 있지만 매매 경로에는 연결하지 않았습니다. |
| **뉴스 판정** (`infrastructure/external/`) | 토스·DART 폴러와 Anthropic 뉴스 판정 클라이언트입니다. |
| **시그널 및 매매** (`application/`, `scripts/news_signal_poller.py`) | 판정을 진입·청산 주문으로 바꿉니다(1주 지정가, 가격 밴드, 일일·종목별 상한, 페이퍼 모드). |
| **브로커** (`infrastructure/brokers/`) | 키움 지정가 주문과 페이퍼·시뮬레이션 브로커를 제공합니다. 시장가 주문 코드는 검증되지 않아 거부합니다. |
| **백테스트 / 리플레이** | 한국 시장 비용 모델로 과거 봉 위에서 라이브 매매 코드를 재현합니다(지정 호스트에서만 실행 — `krx-quant-core` 가드). |
| **리서치** (`scripts/eval/`, `docs/research/`) | 측정 스크립트, 사전 등록(`docs/research/frozen/`), 판정 문서를 둡니다. |
| **인터페이스** | `gptq` CLI, FastAPI 앱, AI 에이전트용 MCP 서버([`docs/mcp/README.md`](docs/mcp/README.md))가 있습니다. |

FastAPI 앱과 `gptq` CLI는 이전 미국 주식 시스템에서 물려받은 골격이라 라이브 매매 경로에서는 쓰지 않습니다. 실제 흐름은 [`ARCHITECTURE.md`](ARCHITECTURE.md)에 정리했습니다.

호가 단위, 비용 모델, 공시 리스크 게이트, 키움 상수 같은 시장 공통 로직은 [`krx-quant-core`](https://github.com/younghwan91/krx-quant-core)에 있으며, 이 저장소의 `risk_gate.py`, `cost_model.py`, `tick_size.py`는 얇은 재수출 래퍼입니다.

## 문서

| 문서 | 내용 |
|---|---|
| [프로젝트 가이드](docs/guide.md) | 전체 설치, 아키텍처, 디렉터리 구조, 환경 설정, 테스트 |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 런타임 데이터 흐름, 계층·호출 그래프, 외부 API·DB·파일·환경 변수 명세 |
| [`AGENTS.md`](AGENTS.md) | 이 저장소에서 작업하는 사람·코딩 에이전트용 규칙과 금지 사항 (`CLAUDE.md`는 심링크) |
| [`AUDIT_MASTER.md`](AUDIT_MASTER.md) | 정적 코드 감사 결과와 패치 로드맵 |
| [`ROADMAP.md`](ROADMAP.md) | 남은 감사 항목의 우선순위(P1~P3), 구조 개선 방향, 실매매 재개 가드레일 |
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
| [`fin-checkup`](https://github.com/younghwan91/fin-checkup) | DART 공시로 상장사 재무를 신호등으로 보여 주는 MCP 서버 |
| [`scalp-it`](https://github.com/younghwan91/scalp-it) | 같은 계좌를 쓰는 스캘핑 리서치·실행 레포 |

## 기여하기

버그 제보와 개선 제안은 [Issues](https://github.com/younghwan91/daytrade-it/issues)에 남겨 주세요. PR을 올릴 때는 `uv run pytest tests/unit --no-cov -q`와 `uv run ruff check .` 통과를 먼저 확인해 주시기 바랍니다.

## 라이선스

[MIT](LICENSE)
