# `src/daytrade_it/infrastructure/external/dart_disclosure_db.py`

> 기준 커밋 `a5f240c` · 27줄 · 계층: infrastructure · 실매매 경로: 예

## 역할
진입 리스크 게이트가 쓰는 최근 DART 공시 리더(scalp-it 의 `data/dart.db`)를 krx-quant-core `krx_quant_core.risk.dart_db` 에서 그대로 재수출하는 얇은 모듈이다(`dart_disclosure_db.py:1-11`, `:15-27`). 로직은 상류에 있다 — CLAUDE.md 가 명시한 의도된 재수출이며, 이 레포에서는 `pyproject.toml:48` 의 `krx-quant-core==0.7.0` 핀만 관리한다. 데이터가 없거나 읽을 수 없거나 오래되면 `DisclosureDataUnavailable` 을 던지고 호출자는 진입을 거부한다(fail-closed, `:8-10`).

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `DartDisclosureDB` | 재수출 클래스 | `(path)`; `hard_disclosure(ticker)` (호출부 기준) | 상류 `krx_quant_core.risk.dart_db` |
| `DisclosureDataUnavailable` | 재수출 예외 | | 결측·손상·지연 데이터 |
| `DEFAULT_LOOKBACK_DAYS`, `DEFAULT_MAX_STALENESS` | 재수출 상수 | | 상류 값(미확인) |

## 데이터 흐름
- **입력**: `src/daytrade_it/application/trading/auto_trader.py:372-383`(`_disclosure_blocks`: `DisclosureDataUnavailable` 이면 `True` = 진입 차단), `src/daytrade_it/interfaces/mcp/tools.py:1014-1021`, `scripts/preopen_check.sh:270-274`(08:45 점검).
- **처리**: 없음(재수출).
- **출력/부작용**: 상류 구현이 SQLite 파일을 읽는다(경로는 호출자가 `tools._DART_DB_PATH` 로 준다, `auto_trader.py:381`).
- **외부 의존**: `krx-quant-core==0.7.0`.

## 상태·동시성
없음(재수출).

## 에러 처리
이 파일에는 없음. 상류가 `DisclosureDataUnavailable` 을 던지고 호출자가 fail-closed 로 처리한다(`auto_trader.py:382-383`).

## 심층 리뷰
발견 없음 (상류 재수출, 의도된 구조).

## 테스트
- `tests/unit/infrastructure/test_dart_disclosure_db.py`: 조회 창 안 hard 공시, 일상 공시 None, 다른 종목 격리, 조회 창 밖 무시, 최신 우선, 파일 없음·지연·손상 시 Unavailable(`:47-104`). 재수출 경로를 통해 상류 동작을 검증한다.

## 관련
- `../../application/trading/auto_trader.py`, `../../interfaces/mcp/tools.py`, `../../../../../scripts/preopen_check.sh`
- 상류: krx-quant-core `krx_quant_core/risk/dart_db.py`
