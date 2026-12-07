"""Prompt v5 (issue #24): a cacheable system block, and the live v2 bytes left untouched.

v5 is evaluation-only. The daemon keeps calling ``build_prompt`` (v2); these tests pin
v2's request bytes to a golden copy so the v5 work cannot change what the daemon sends.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from daytrade_it.infrastructure.external import anthropic_client
from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    PROMPT_VERSION,
    PROMPT_VERSION_V5,
    build_prompt,
    build_prompt_v5,
    request_payload,
)

_ROOT = Path(__file__).resolve().parents[3]
PREREG = _ROOT / "docs/research/frozen/2026-12-08-prompt-v5-prereg.json"

#: Haiku 5.5's minimum cacheable prefix (tokens). A shorter system block is silently
#: not cached -- the bug this issue fixes.
MIN_CACHE_PREFIX_TOKENS = 512
#: "Comfortably over": the conservative estimate must clear the minimum by 25 %.
CACHE_PREFIX_MARGIN = 1.25
#: Conservative chars-per-token assumption (a LOWER bound on the token count). Claude's
#: tokenizer splits Hangul finer than 2 syllables per token and other text finer than
#: 4 characters per token, so counting Hangul at 2 chars/token and everything else at
#: 4 chars/token undercounts; the real count is checked in the run via
#: usage.cache_creation_input_tokens.
HANGUL_CHARS_PER_TOKEN = 2
OTHER_CHARS_PER_TOKEN = 4

_HANGUL = re.compile(r"[가-힣]")

_PAIR = {
    "code": "005930",
    "name": "삼성전자",
    "market": "KOSPI",
    "sector": "전기전자",
    "title": "수주 공시",
    "body": "요약",
    "category": "공시",
}
_OTHER_PAIR = {
    "code": "000660",
    "name": "SK하이닉스",
    "market": None,
    "sector": None,
    "title": "HBM 공급 계약 체결",
    "body": "SK하이닉스가 1조원 규모 공급 계약을 맺었다.",
    "category": None,
}


def conservative_token_estimate(text: str) -> int:
    """Lower-bound token count: Hangul at 2 chars/token, everything else at 4."""
    hangul = len(_HANGUL.findall(text))
    other = len(text) - hangul
    return hangul // HANGUL_CHARS_PER_TOKEN + other // OTHER_CHARS_PER_TOKEN


# --- v5 ----------------------------------------------------------------------


def test_v5_system_clears_the_cache_minimum_with_margin() -> None:
    system, _ = build_prompt_v5(**_PAIR)
    estimate = conservative_token_estimate(system)
    assert estimate >= MIN_CACHE_PREFIX_TOKENS * CACHE_PREFIX_MARGIN, estimate


def test_v5_system_block_carries_cache_control() -> None:
    system, user = build_prompt_v5(**_PAIR)
    payload = request_payload(DEFAULT_MODEL, system, user)
    block = {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
    assert payload["system"] == [block]
    assert payload["model"] == "claude-haiku-5-5"
    assert payload["thinking"] == {"type": "disabled"}
    assert "temperature" not in payload
    assert payload["messages"] == [{"role": "user", "content": user}]


def test_v5_system_names_no_company_and_holds_no_article_or_placeholder() -> None:
    system_a, user_a = build_prompt_v5(**_PAIR)
    system_b, user_b = build_prompt_v5(**_OTHER_PAIR)
    # One constant prefix for every pair -> one cache entry.
    assert system_a == system_b == anthropic_client._SYSTEM_V5
    names_and_article = (
        _PAIR["code"],
        _PAIR["name"],
        _OTHER_PAIR["code"],
        _OTHER_PAIR["name"],
        _OTHER_PAIR["title"],
        _OTHER_PAIR["body"],
    )
    for text in names_and_article:
        assert text not in system_a, text
    assert _OTHER_PAIR["body"] in user_b
    assert re.search(r"\{[a-z_]*\}", system_a) is None
    assert "이 종목" in system_a
    # Every fixed field definition lives in the system block, none in the user part.
    for field in ("subject:", "sentiment_direction:", "scale_vs_size:", "출력 형식 예시"):
        assert field in system_a
        assert field not in user_a


def test_v5_user_carries_only_stock_and_article() -> None:
    _, user = build_prompt_v5(**_PAIR)
    expected = "이 종목: 삼성전자(005930, KOSPI, 업종: 전기전자)\n\n제목: 수주 공시\n본문(요약): 요약\n분류: 공시"
    assert user == expected
    _, other = build_prompt_v5(**_OTHER_PAIR)
    assert other.startswith("이 종목: SK하이닉스(000660, -, 업종: -)\n")
    assert "본문(요약): SK하이닉스가 1조원 규모 공급 계약을 맺었다." in other
    assert other.endswith("분류: ")


def test_v5_text_is_the_preregistered_text() -> None:
    design = json.loads(PREREG.read_text(encoding="utf-8"))["design"]
    assert anthropic_client._SYSTEM_V5 == "\n".join(design["system_lines"])
    assert anthropic_client._USER_TEMPLATE_V5 == "\n".join(design["user_template_lines"])


def test_live_prompt_version_stays_v2() -> None:
    assert PROMPT_VERSION == "v2"
    assert PROMPT_VERSION_V5 == "v5"


# --- v2 golden: the daemon's request bytes must not move ------------------------

GOLDEN_V2_SYSTEM = """너는 한국 상장사 기사에서 고정 스키마 필드를 채우는 추출기다.

규칙:
- 주어진 텍스트에 적힌 내용만 쓴다. 배경지식으로 보충하지 않는다.
- 이 작업에 시세 판단은 포함되지 않는다. 스키마에 없는 것은 답하지 않는다.
- 근거가 없으면 가장 보수적인 값(unknown 또는 0)을 고른다.
- 출력은 JSON 객체 하나뿐이다. 코드펜스·설명·주석을 붙이지 않는다."""

GOLDEN_V2_USER = """다음은 삼성전자(005930, KOSPI, 업종: 전기전자) 관련으로 분류된 기사다.

제목: 수주 공시
본문(요약): 요약
분류: 공시

아래 필드를 채운 JSON 객체 하나만 출력하라. 모든 판단은 **삼성전자** 기준이다.

subject: 이 기사에서 삼성전자의 비중. main(기사의 주인공) / partial(여러 회사 중 하나로 비중 있게 다룸) / mention(업계 나열·지나가는 언급·다른 회사가 주인공)
reports_price_move: 기사가 삼성전자의 **이미 일어난** 주가 움직임(급등·급락·상한가·하한가·신고가·장 마감 시세)을 주요 내용으로 보도하는가. true / false
material_type: 재료 유형. 다음 중 하나 — 수주 / 실적 / 신약 / 증설 / 정책 / 테마 / 루머 / 지분 / 기타
persistence: 실적에 반영되는 지속성. one_off / multi_quarter / structural
specificity: 구체성. 0(방향만) / 1(대상·시기 중 하나) / 2(둘 다, 금액 없음) / 3(금액·기간·상대방 모두)
freshness: new(처음 알려짐) / follow_up(기존 건 진행 경과) / repeat(이미 알려진 내용의 재보도·해설·칼럼)
surprise: 이 내용이 기존 기대와 얼마나 다른가. 0(예상된 일·일정대로) / 1(다소 뜻밖) / 2(크게 뜻밖)
sentiment_direction: 삼성전자 사업에 미치는 방향. -1 / 0 / 1
sentiment_strength: 그 방향의 강도. 0 / 1 / 2 / 3
scale_vs_size: 삼성전자 규모 대비 사안의 크기. unknown / small / medium / large

규칙: 본문에 없는 내용은 추정하지 않는다. 인터뷰·칼럼·업계 동향 기사는 대체로 repeat 이고 강도가 낮다.

출력 형식 예시:
{"subject":"main","reports_price_move":false,"material_type":"수주","persistence":"multi_quarter","specificity":3,"freshness":"new","surprise":1,"sentiment_direction":1,"sentiment_strength":2,"scale_vs_size":"medium"}"""


def test_v2_payload_bytes_are_unchanged() -> None:
    """Golden copy of what score_article POSTs for one pair, key order included."""
    system, user = build_prompt(**_PAIR)
    assert system == GOLDEN_V2_SYSTEM
    assert user == GOLDEN_V2_USER
    expected = {
        "model": "claude-haiku-5-5",
        "system": [
            {"type": "text", "text": GOLDEN_V2_SYSTEM, "cache_control": {"type": "ephemeral"}}
        ],
        "max_tokens": 400,
        "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": GOLDEN_V2_USER}],
    }
    sent = json.dumps(request_payload(DEFAULT_MODEL, system, user), ensure_ascii=False)
    assert sent.encode("utf-8") == json.dumps(expected, ensure_ascii=False).encode("utf-8")
