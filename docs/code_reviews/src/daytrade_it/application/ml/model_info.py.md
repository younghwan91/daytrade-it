# `src/daytrade_it/application/ml/model_info.py`

> 기준 커밋 `a5f240c` · 52줄 · 계층: application · 실매매 경로: 아니오

## 역할
모델 레지스트리 항목(이름·버전·생성시각·지표·파라미터·단계·아티팩트 경로)을 담는 dataclass 와 JSON 직렬화다(`model_info.py:9-52`).
`registry.py:9,59,107-115` 와 `predictor.py:16,40` 만 쓴다. 두 모듈 모두 런타임 호출자가 없어 미사용이다.
`interfaces/mcp/tools.py:267` 과 `interfaces/api/routers/models.py:24` 에 같은 이름의 별도 pydantic 모델이 있으나 이 파일과 무관하다.

## 공개 API
| 이름 | 종류 | 시그니처(요약) | 설명 |
|---|---|---|---|
| `ModelInfo` | dataclass | `name, version, created_at, metrics={}, parameters={}, stage="development", artifact_path=Path()` | `__post_init__` 에서 stage 검증·경로 변환(`:21-27`) |
| `ModelInfo.to_dict` | 메서드 | `() -> dict` | ISO 시각·문자열 경로(`:29-39`) |
| `ModelInfo.from_dict` | classmethod | `(data) -> ModelInfo` | 역변환(`:41-52`) |

## 데이터 흐름
- **입력**: `registry.py:107-115`(등록), `registry.py:59`(`registry.json` 로드).
- **처리**: 검증 → 직렬화/역직렬화.
- **출력/부작용**: 없음(순수 데이터).
- **외부 의존**: 표준 라이브러리만.

## 상태·동시성
가변 dataclass. `registry.py:244` 이 `stage` 를 직접 바꾼다(`__post_init__` 검증을 우회하지만 호출 전 `registry.py:234-236` 이 같은 집합으로 검증한다).

## 에러 처리
잘못된 stage 는 `ValueError`(`:24-25`). `from_dict` 의 필수 키 누락은 `KeyError`.

## 심층 리뷰
| # | 심각도 | 위치 | 문제 | 제안 |
|---|---|---|---|---|
| 1 | Low | `:19`, `:51` | `artifact_path` 기본값 `Path()` 는 현재 디렉터리(`.`)다. `registry.py:288` 의 `delete_model` 은 `artifact_path.parent` 를 `rmtree` 하므로, 경로가 비어 있는 항목을 지우면 `Path('.').parent == Path('.')` → 현재 작업 디렉터리를 통째로 지운다. | 빈 경로를 허용하지 않거나 `delete_model` 에서 `storage_path` 하위인지 검사한다(registry 문서 #2 참고). |
| 2 | Low | `:23`, `registry.py:234` | 단계 집합이 두 곳에 중복 정의돼 있다. | 모듈 상수 하나로 모은다. |

## 테스트
이 파일을 import 하는 테스트는 없다. `to_dict`/`from_dict` 왕복, stage 검증 미검증.

## 관련
- [registry.py](registry.py.md), [predictor.py](predictor.py.md)
