# `src/daytrade_it/shared/logging/__init__.py`

> 기준 커밋 `a5f240c` · 27줄 · 계층: shared · 실매매 경로: 간접

## 역할
`logger.py` 의 공개 이름 10개를 다시 내보내는 패키지 진입점이다(`__init__.py:3-27`). 데몬·클라이언트 모듈은 `from daytrade_it.shared.logging import get_logger` 로 이 경로를 쓴다(예: `scripts/news_signal_poller.py:102`). 로직은 없다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `configure_logging` | function | [`logger.py`](logger.py.md) 참고 | |
| `get_logger` | function | `(name=None)` | 첫 호출 시 자동 설정 |
| `generate_correlation_id`, `get_correlation_id`, `set_correlation_id`, `correlation_id_context` | function/CM | | correlation ID |
| `bind_context`, `unbind_context`, `clear_context` | function | | structlog 컨텍스트 변수 |
| `LoggingMiddleware` | ASGI middleware | | 런타임 미사용 |

`correlation_id_ctx`(`logger.py:21`)는 다시 내보내지 않는다.

## 데이터 흐름
- **입력**: `get_logger` 임포트 모듈 13곳(목록은 [`logger.py`](logger.py.md) "입력").
- **처리**: 임포트만.
- **출력/부작용**: 없음(자동 설정은 `get_logger` 첫 호출 때 일어난다).
- **외부 의존**: `structlog`.

## 상태·동시성
없음.

## 에러 처리
해당 없음.

## 심층 리뷰
발견 없음(재수출뿐). 구현 결함은 [`logger.py`](logger.py.md) 에 적었다.

## 테스트
직접 테스트 없음.

## 관련
- [`logger.py`](logger.py.md)
