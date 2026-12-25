"""Anthropic (Claude) news-material scorer.

Fixed-schema fact extraction, ported from scalp-it's `score/` package: the
LLM only fills fields about the article, under a prompt with no trading-
judgment language; a deterministic formula turns the fields into a score.

Prompt `v2` (2026-09-13) is the version that was measured against real
outcomes -- see `docs/research/2026-09-13-news-prompt-eval.md` and
`scripts/eval/eval_news_prompts.py`, which holds the identical prompt text.
Changes from the scalp-it port (`v1`), each backed by that eval:

- The prompt names the company (name, market, sector), not just the
  6-digit code. The model cannot reliably tell that 088350 is 한화생명.
- `subject` (main/partial/mention): Toss tags every company an article
  touches. On the dev split, `mention` pairs had ~0 excess return vs +2.2%
  for `main`; they score 0.
- `reports_price_move` and `surprise` are NOT used in the score --
  dropping price-move reports hurt on dev, and surprise changed nothing as
  a score term. `surprise` DOES decide live entry order: when one poll
  yields several signals, `auto_trader.rank_batch` (and the replay in
  `application/replay/day_replay.py`) enters them by (-surprise, -score),
  so the highest-surprise names take the slots first.
  `reports_price_move` is recorded for later analysis.
- A direct "how will it trade" prompt (v3) scored worse than the
  all-articles baseline, so judgment stays in code, not in the prompt.

Toss gives only ~300-char summaries; full article text isn't fetched.
No SDK dependency: a raw httpx call, same as scalp-it's provider.

모델은 Claude Haiku 5.5 (`claude-haiku-5-5`). v2 가 측정·운영된 건 Haiku 4.5
(`claude-haiku-4-5-20251001`) 였고, 2026-10-12 부터 Haiku 5.5 만 쓴다 — 그
4.5 결과는 `data/legacy/` 에 보관했다. 요청 모양은 swing-it `news/judge.py`
와 같다(:func:`request_payload`).
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, fields
from typing import Any

import httpx

from daytrade_it.domain.value_objects import Sentiment, SentimentLabel
from daytrade_it.shared.config.runtime_env import AnthropicEnv, secret_value
from daytrade_it.shared.errors.exceptions import ExternalAPIError
from daytrade_it.shared.logging import get_logger

logger = get_logger(__name__)

PROMPT_VERSION = "v2"

# --- Fixed schema -----------------------------------------------------------

MATERIAL_TYPES: tuple[str, ...] = (
    "수주",
    "실적",
    "신약",
    "증설",
    "정책",
    "테마",
    "루머",
    "지분",
    "기타",
)
SUBJECT_LEVELS: tuple[str, ...] = ("main", "partial", "mention")
PERSISTENCE_LEVELS: tuple[str, ...] = ("one_off", "multi_quarter", "structural")
FRESHNESS_LEVELS: tuple[str, ...] = ("repeat", "follow_up", "new")
SCALE_LEVELS: tuple[str, ...] = ("unknown", "small", "medium", "large")

_CATEGORICAL = {
    "subject": SUBJECT_LEVELS,
    "material_type": MATERIAL_TYPES,
    "persistence": PERSISTENCE_LEVELS,
    "freshness": FRESHNESS_LEVELS,
    "scale_vs_size": SCALE_LEVELS,
}
_NUMERIC = {
    "specificity": (0, 1, 2, 3),
    "surprise": (0, 1, 2),
    "sentiment_direction": (-1, 0, 1),
    "sentiment_strength": (0, 1, 2, 3),
}
_BOOLEAN = ("reports_price_move",)

_PERSISTENCE_SCORE = {"one_off": 0.0, "multi_quarter": 1.0, "structural": 2.0}
_FRESHNESS_SCORE = {"repeat": 0.0, "follow_up": 1.0, "new": 2.0}
_SCALE_SCORE = {"unknown": 0.0, "small": 1.0, "medium": 2.0, "large": 3.0}
_MAGNITUDE_WEIGHTS = {"persistence": 0.5, "scale": 0.3, "specificity": 0.2}
_MAGNITUDE_MAX = (
    _MAGNITUDE_WEIGHTS["persistence"] * max(_PERSISTENCE_SCORE.values())
    + _MAGNITUDE_WEIGHTS["scale"] * max(_SCALE_SCORE.values())
    + _MAGNITUDE_WEIGHTS["specificity"] * max(_NUMERIC["specificity"])
)

#: |score| above this is BULLISH/BEARISH. It is also the BUY threshold the
#: eval used, which works because `SignalGenerator.generate_from_news()`
#: returns nothing for a NEUTRAL sentiment.
SIGNAL_THRESHOLD = 0.15


class SchemaError(ValueError):
    """LLM output didn't match the fixed schema -- caller's cue to retry.

    Raised by the parser only. `AnthropicClient.score_article` retries on it and, when
    the retries run out, raises `ArticleSchemaError` instead.
    """


class ArticleSchemaError(ExternalAPIError):
    """Every reply for one (article, company) pair violated the schema.

    The API answered, so the article is the likely cause. A type of its own lets callers
    tell this from an outage.
    """


@dataclass(frozen=True)
class ArticleFeatures:
    """Fields extracted from one (article, company) pair.

    Attributes:
        subject: Company's weight in the article: ``main``/``partial``/``mention``.
        reports_price_move: Whether the article mainly reports a price move that
            already happened. Recorded only; not used in ``score()``.
        material_type: One of ``MATERIAL_TYPES``.
        persistence: ``one_off``/``multi_quarter``/``structural``.
        specificity: 0-3, how concrete the material is.
        freshness: ``repeat``/``follow_up``/``new``.
        surprise: 0-2. Not used in ``score()``; orders same-poll entries
            (``auto_trader.rank_batch``: surprise desc, then score desc).
        sentiment_direction: -1, 0 or 1 for the company's business.
        sentiment_strength: 0-3.
        scale_vs_size: ``unknown``/``small``/``medium``/``large`` relative to the company.
    """

    subject: str
    reports_price_move: bool
    material_type: str
    persistence: str
    specificity: int
    freshness: str
    surprise: int
    sentiment_direction: int
    sentiment_strength: int
    scale_vs_size: str

    def magnitude(self) -> float:
        """How large/durable/specific the material is, in [0, 1].

        Returns:
            Weighted persistence/scale/specificity score divided by its maximum.
        """
        raw = (
            _MAGNITUDE_WEIGHTS["persistence"] * _PERSISTENCE_SCORE[self.persistence]
            + _MAGNITUDE_WEIGHTS["scale"] * _SCALE_SCORE[self.scale_vs_size]
            + _MAGNITUDE_WEIGHTS["specificity"] * self.specificity
        )
        return raw / _MAGNITUDE_MAX

    def score(self) -> float:
        """Signed material score in [-1, 1] -- the evaluated v2 rule.

        Returns:
            0.0 for ``mention``; otherwise direction x strength/3, scaled by
            ``0.5 + 0.5 * magnitude()``, halved for ``repeat``, clipped to [-1, 1].
        """
        if self.subject == "mention":
            return 0.0
        s = self.sentiment_direction * (self.sentiment_strength / 3.0)
        s *= 0.5 + 0.5 * self.magnitude()
        if self.freshness == "repeat":
            s *= 0.5
        return max(-1.0, min(1.0, s))

    def to_sentiment(self) -> Sentiment:
        """Map onto the domain `Sentiment`.

        `confidence` is informational only (specificity + freshness). The
        poller runs `SignalGenerator` with `min_confidence=0` so that the
        BUY set is exactly `score() > SIGNAL_THRESHOLD`, which is what was
        measured -- a second confidence gate was never evaluated.

        Returns:
            ``Sentiment`` with ``score()``, a BULLISH/BEARISH label when
            ``|score| > SIGNAL_THRESHOLD`` (else NEUTRAL), and the
            informational confidence in [0, 1].
        """
        score = self.score()
        confidence = 0.5 * (self.specificity / 3.0) + 0.5 * (_FRESHNESS_SCORE[self.freshness] / 2.0)
        if score > SIGNAL_THRESHOLD:
            label = SentimentLabel.BULLISH
        elif score < -SIGNAL_THRESHOLD:
            label = SentimentLabel.BEARISH
        else:
            label = SentimentLabel.NEUTRAL
        return Sentiment(score=score, label=label, confidence=confidence)


def _extract_json_object(text: str) -> dict[str, Any]:
    """Pull the first JSON object out of `text` (tolerates fences/prose).

    Args:
        text: Raw model output.

    Returns:
        The decoded object spanning the first balanced ``{...}``.

    Raises:
        SchemaError: If there is no ``{``, the braces never balance, or the
            span is not valid JSON.
    """
    start = text.find("{")
    if start < 0:
        raise SchemaError(f"No JSON object in response: {text[:120]!r}")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    result: dict[str, Any] = json.loads(text[start : i + 1])
                    return result
                except json.JSONDecodeError as exc:
                    raise SchemaError(f"JSON parse failed: {exc}") from exc
    raise SchemaError(f"Unterminated JSON object: {text[:120]!r}")


def _as_int(name: str, value: object) -> int:
    """Coerce a schema field to ``int`` via its stripped string form.

    Args:
        name: Field name, for the error message.
        value: Raw field value from the model's JSON.

    Returns:
        The integer value.

    Raises:
        SchemaError: If the value does not parse as an integer.
    """
    try:
        return int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise SchemaError(f"{name} is not an int: {value!r}") from exc


def _as_bool(name: str, value: object) -> bool:
    """Coerce a schema field to ``bool``; accepts a bool or "true"/"false" (any case).

    Args:
        name: Field name, for the error message.
        value: Raw field value from the model's JSON.

    Returns:
        The boolean value.

    Raises:
        SchemaError: If the value is neither a bool nor "true"/"false".
    """
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "false"):
        return text == "true"
    raise SchemaError(f"{name} is not a bool: {value!r}")


def parse_features(raw: str | dict[str, Any]) -> ArticleFeatures:
    """Validate model output against the fixed schema.

    Args:
        raw: Model response text (the first JSON object is extracted) or an
            already-decoded dict.

    Returns:
        The validated ``ArticleFeatures``.

    Raises:
        SchemaError: If a field is missing, a categorical/numeric value is outside
            its allowed set, a boolean is malformed, or no JSON object is found.
    """
    payload = raw if isinstance(raw, dict) else _extract_json_object(raw)

    for field in fields(ArticleFeatures):
        if field.name not in payload:
            raise SchemaError(f"Missing field: {field.name}")

    values: dict[str, Any] = {}
    for name, allowed_strings in _CATEGORICAL.items():
        value = str(payload[name]).strip()
        if value not in allowed_strings:
            raise SchemaError(f"{name} outside allowed set: {value!r}")
        values[name] = value
    for name, allowed_numbers in _NUMERIC.items():
        number = _as_int(name, payload[name])
        if number not in allowed_numbers:
            raise SchemaError(f"{name} outside allowed range: {number}")
        values[name] = number
    for name in _BOOLEAN:
        values[name] = _as_bool(name, payload[name])

    return ArticleFeatures(**values)


# --- Prompt (identical to USER_V2 in scripts/eval/eval_news_prompts.py) -----

_SYSTEM = """너는 한국 상장사 기사에서 고정 스키마 필드를 채우는 추출기다.

규칙:
- 주어진 텍스트에 적힌 내용만 쓴다. 배경지식으로 보충하지 않는다.
- 이 작업에 시세 판단은 포함되지 않는다. 스키마에 없는 것은 답하지 않는다.
- 근거가 없으면 가장 보수적인 값(unknown 또는 0)을 고른다.
- 출력은 JSON 객체 하나뿐이다. 코드펜스·설명·주석을 붙이지 않는다."""

_USER_TEMPLATE = """다음은 {name}({code}, {market}, 업종: {sector}) 관련으로 분류된 기사다.

제목: {title}
본문(요약): {body}
분류: {category}

아래 필드를 채운 JSON 객체 하나만 출력하라. 모든 판단은 **{name}** 기준이다.

subject: 이 기사에서 {name}의 비중. main(기사의 주인공) / partial(여러 회사 중 하나로 비중 있게 다룸) / mention(업계 나열·지나가는 언급·다른 회사가 주인공)
reports_price_move: 기사가 {name}의 **이미 일어난** 주가 움직임(급등·급락·상한가·하한가·신고가·장 마감 시세)을 주요 내용으로 보도하는가. true / false
material_type: 재료 유형. 다음 중 하나 — {material_types}
persistence: 실적에 반영되는 지속성. one_off / multi_quarter / structural
specificity: 구체성. 0(방향만) / 1(대상·시기 중 하나) / 2(둘 다, 금액 없음) / 3(금액·기간·상대방 모두)
freshness: new(처음 알려짐) / follow_up(기존 건 진행 경과) / repeat(이미 알려진 내용의 재보도·해설·칼럼)
surprise: 이 내용이 기존 기대와 얼마나 다른가. 0(예상된 일·일정대로) / 1(다소 뜻밖) / 2(크게 뜻밖)
sentiment_direction: {name} 사업에 미치는 방향. -1 / 0 / 1
sentiment_strength: 그 방향의 강도. 0 / 1 / 2 / 3
scale_vs_size: {name} 규모 대비 사안의 크기. unknown / small / medium / large

규칙: 본문에 없는 내용은 추정하지 않는다. 인터뷰·칼럼·업계 동향 기사는 대체로 repeat 이고 강도가 낮다.

출력 형식 예시:
{{"subject":"main","reports_price_move":false,"material_type":"수주","persistence":"multi_quarter","specificity":3,"freshness":"new","surprise":1,"sentiment_direction":1,"sentiment_strength":2,"scale_vs_size":"medium"}}"""


#: Shadow variant v4: identical questions, full article body instead of the
#: dashboard summary. Scored and recorded alongside v2 but never used for
#: signals -- on the 2026-09-13 eval the dev and test splits disagreed on
#: whether full text helps (docs/research/2026-09-13-news-prompt-eval.md), so
#: it is being compared on forward data first.
_USER_TEMPLATE_FULL_BODY = _USER_TEMPLATE.replace("본문(요약): {body}", "본문: {body}")


def build_prompt(
    *,
    code: str,
    name: str,
    market: str | None,
    sector: str | None,
    title: str,
    body: str,
    category: str | None,
    full_body: bool = False,
) -> tuple[str, str]:
    """Build the v2 (or full-body v4 shadow) prompt for one (article, company) pair.

    Args:
        code: Six-digit KRX code.
        name: Company name.
        market: Market name; ``"-"`` when None.
        sector: Sector name; ``"-"`` when None.
        title: Article title.
        body: Dashboard summary, or the full body when ``full_body``.
        category: Toss category; empty when None.
        full_body: Use the v4 shadow template that labels ``body`` as the full text.

    Returns:
        ``(system, user)`` prompt texts.
    """
    template = _USER_TEMPLATE_FULL_BODY if full_body else _USER_TEMPLATE
    user = template.format(
        code=code.strip(),
        name=name.strip(),
        market=market or "-",
        sector=sector or "-",
        title=title.strip(),
        body=body.strip(),
        category=category or "",
        material_types=" / ".join(MATERIAL_TYPES),
    )
    return _SYSTEM, user


# --- Prompt v5 (evaluation only; the daemon still runs v2) ------------------
# Issue #24: v2's cache_control system block (`_SYSTEM`, ~200 chars) is below
# Haiku 5.5's 512-token minimum cache prefix and the fixed field definitions sit
# in the user part after the article, so nothing is cached. v5 moves every fixed
# instruction into one constant system block that names no company ("이 종목")
# and sends only the stock and the article as user. The text is frozen in
# docs/research/frozen/2026-12-08-prompt-v5-prereg.json (`design.system_lines`,
# `design.user_template_lines`); a unit test keeps the two identical. Nothing in
# the live path calls `build_prompt_v5` until the prereg's adoption rule, the
# live-switch conditions of its amend1 (replay_parity --paper, a paper-daemon
# smoke, a forward-gate amend) and the user's approval say so.

#: Prompt-version tag of v5 (``PROMPT_VERSION`` stays ``"v2"`` for the daemon).
PROMPT_VERSION_V5 = "v5"

_SYSTEM_V5 = """\
너는 한국 상장사 기사에서 고정 스키마 필드를 채우는 추출기다.

입력:
- user 메시지의 첫 줄 "이 종목:" 뒤에 판정 대상 회사의 이름·종목코드·시장·업종이 있다. 이 지시문에서 "이 종목"은 그 회사를 가리킨다. 시장·업종이 "-" 이면 그 정보가 없다는 뜻이다.
- 그다음 줄들에 기사 제목, 본문(요약), 분류가 있다. 이 기사는 이 종목 관련으로 분류된 기사다. 본문은 원문 전체가 아니라 짧은 요약이고, 분류는 비어 있을 수 있다.

규칙:
- 주어진 텍스트에 적힌 내용만 쓴다. 배경지식으로 보충하지 않는다.
- 이 작업에 시세 판단은 포함되지 않는다. 스키마에 없는 것은 답하지 않는다.
- 근거가 없으면 가장 보수적인 값(unknown 또는 0)을 고른다.
- 모든 판단은 **이 종목** 기준이다. 기사에 다른 회사가 함께 나와도 이 종목에 대해서만 답한다.
- 본문에 없는 내용은 추정하지 않는다. 인터뷰·칼럼·업계 동향 기사는 대체로 repeat 이고 강도가 낮다.
- 출력은 JSON 객체 하나뿐이다. 코드펜스·설명·주석을 붙이지 않는다.

아래 필드를 모두 채운다.

subject: 이 기사에서 이 종목의 비중. main(기사의 주인공) / partial(여러 회사 중 하나로 비중 있게 다룸) / mention(업계 나열·지나가는 언급·다른 회사가 주인공)
reports_price_move: 기사가 이 종목의 **이미 일어난** 주가 움직임(급등·급락·상한가·하한가·신고가·장 마감 시세)을 주요 내용으로 보도하는가. true / false
material_type: 재료 유형. 다음 중 하나 — 수주 / 실적 / 신약 / 증설 / 정책 / 테마 / 루머 / 지분 / 기타
persistence: 실적에 반영되는 지속성. one_off / multi_quarter / structural
specificity: 구체성. 0(방향만) / 1(대상·시기 중 하나) / 2(둘 다, 금액 없음) / 3(금액·기간·상대방 모두)
freshness: new(처음 알려짐) / follow_up(기존 건 진행 경과) / repeat(이미 알려진 내용의 재보도·해설·칼럼)
surprise: 이 내용이 기존 기대와 얼마나 다른가. 0(예상된 일·일정대로) / 1(다소 뜻밖) / 2(크게 뜻밖)
sentiment_direction: 이 종목 사업에 미치는 방향. -1 / 0 / 1
sentiment_strength: 그 방향의 강도. 0 / 1 / 2 / 3
scale_vs_size: 이 종목 규모 대비 사안의 크기. unknown / small / medium / large

material_type 값의 뜻:
- 수주: 공급·납품·용역 계약의 체결이나 해지
- 실적: 매출·영업이익·순이익의 발표, 잠정치, 전망
- 신약: 임상 단계 진입·결과, 품목 허가, 기술이전
- 증설: 공장·설비·생산능력 투자
- 정책: 정부·국회·규제 기관의 제도·예산·규제 변화
- 테마: 개별 사건 없이 업종·테마 흐름으로 묶여 다뤄짐
- 루머: 회사가 확인하지 않은 설·관측 보도
- 지분: 지분 취득·처분, 최대주주 변경, 자사주, 유상증자·전환사채
- 기타: 위 어디에도 해당하지 않음

값의 형식:
- subject·material_type·persistence·freshness·scale_vs_size 는 위에 적힌 값 중 하나를 글자 그대로 쓴다.
- specificity·surprise·sentiment_direction·sentiment_strength 는 정수로 쓴다.
- reports_price_move 는 true 또는 false 로 쓴다.
- 키 이름을 바꾸거나 필드를 더하거나 빼지 않는다.

출력 형식 예시:
{"subject":"main","reports_price_move":false,"material_type":"수주","persistence":"multi_quarter","specificity":3,"freshness":"new","surprise":1,"sentiment_direction":1,"sentiment_strength":2,"scale_vs_size":"medium"}"""

_USER_TEMPLATE_V5 = """\
이 종목: {name}({code}, {market}, 업종: {sector})

제목: {title}
본문(요약): {body}
분류: {category}"""


def build_prompt_v5(
    *,
    code: str,
    name: str,
    market: str | None,
    sector: str | None,
    title: str,
    body: str,
    category: str | None,
) -> tuple[str, str]:
    """Build the v5 prompt for one (article, company) pair (evaluation only, issue #24).

    The system text is the same constant for every pair, so it forms a cacheable
    prefix; the user text carries only the stock and the article. Same inputs and
    the same ``"-"``/``""`` defaults as :func:`build_prompt`.

    Args:
        code: Six-digit KRX code.
        name: Company name.
        market: Market name; ``"-"`` when None.
        sector: Sector name; ``"-"`` when None.
        title: Article title.
        body: Dashboard summary.
        category: Toss category; empty when None.

    Returns:
        ``(system, user)`` prompt texts.
    """
    user = _USER_TEMPLATE_V5.format(
        code=code.strip(),
        name=name.strip(),
        market=market or "-",
        sector=sector or "-",
        title=title.strip(),
        body=body.strip(),
        category=category or "",
    )
    return _SYSTEM_V5, user


# --- HTTP call ---------------------------------------------------------------

DEFAULT_MODEL = "claude-haiku-5-5"
_MAX_OUTPUT_TOKENS = 400
_MAX_RETRIES = 2
#: Messages API endpoint and the `anthropic-version` header it is called with.
_MESSAGES_URL = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_VERSION = "2023-06-01"
#: Per-request timeout of the shared `httpx.AsyncClient`, seconds.
_HTTP_TIMEOUT_S = 30.0

# --- Transient-error retry (issue #18) ---------------------------------------
# One `_complete` call runs inside the poller's single loop: while it waits, no
# other pair is judged and `trader.manage` (exits) does not tick. The daemon
# polls Toss every 20 s (`news_signal_daemon.sh`) and manages every 30 s
# (`MANAGE_TICK_SECONDS`), so the whole retry episode of one request is capped
# at one poll interval: a new attempt starts only if the time already spent
# plus the next wait stays within `_HTTP_RETRY_BUDGET_S`. The attempt in flight
# is still bounded by `_HTTP_TIMEOUT_S`, so a request that itself hangs to the
# 30 s timeout uses up the budget and is raised without a retry (as before).
# Fast failures (429/529/5xx answered in < 1 s, refused connections) get at
# most two retries after waits of 0.5-1 s and 1-2 s, or `retry-after` capped
# at 5 s -- at most ~10 s of sleeping per request.

#: Total tries per request, including the first (two retries).
_HTTP_MAX_ATTEMPTS = 3
#: Wall-clock budget of one request's retry episode, seconds (= the 20 s poll).
_HTTP_RETRY_BUDGET_S = 20.0
#: Backoff before retry n (1-based) is ``min(cap, base * 2**(n-1))``, then
#: "equal jitter": uniformly scaled into [50 %, 100 %] of that value.
_BACKOFF_BASE_S = 1.0
_BACKOFF_CAP_S = 4.0
#: Upper bound on a server-sent ``retry-after``; a longer ask is cut to this
#: (the budget check then decides whether waiting is still worth it).
_RETRY_AFTER_CAP_S = 5.0
#: Statuses worth another try: 429 rate limit, 529 overloaded, and server-side
#: 5xx. 501 (not implemented) and 505 (HTTP version) are permanent and are
#: excluded; every other 4xx (400/401/403/404/413...) is the request's fault
#: and is never retried.
_NON_RETRYABLE_5XX = frozenset({501, 505})
_RETRYABLE_EXTRA_STATUSES = frozenset({429, 529})
#: Transport failures worth another try: timeouts, connect/read/write errors
#: (`NetworkError`) and the server dropping the connection mid-response.
#: Proxy/unsupported-protocol/local-protocol errors are configuration bugs.
_RETRYABLE_TRANSPORT_ERRORS: tuple[type[httpx.TransportError], ...] = (
    httpx.TimeoutException,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)


def is_retryable_status(status: int) -> bool:
    """Whether an HTTP status from the Messages API is transient.

    Args:
        status: HTTP status code of a non-2xx response.

    Returns:
        True for 429, 529 and 5xx other than 501/505; False otherwise.
    """
    if status in _RETRYABLE_EXTRA_STATUSES:
        return True
    return 500 <= status <= 599 and status not in _NON_RETRYABLE_5XX


def _retry_after_seconds(header: str | None) -> float | None:
    """Parse a ``retry-after`` header given in seconds.

    Args:
        header: Raw header value, or None when absent.

    Returns:
        The non-negative wait in seconds, or None when absent or not a finite number
        (an HTTP-date form falls back to the backoff schedule).
    """
    if header is None:
        return None
    try:
        seconds = float(header.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def retry_delay(attempt: int, retry_after: str | None, jitter: float) -> float:
    """Wait before the retry that follows failed try ``attempt``.

    Args:
        attempt: 1-based number of the try that just failed.
        retry_after: The response's ``retry-after`` header, if any.
        jitter: A number in [0, 1) that spreads the backoff.

    Returns:
        ``retry-after`` capped at ``_RETRY_AFTER_CAP_S`` when the header is a
        number; otherwise the capped exponential backoff with equal jitter.
    """
    server_ask = _retry_after_seconds(retry_after)
    if server_ask is not None:
        return min(server_ask, _RETRY_AFTER_CAP_S)
    backoff = min(_BACKOFF_CAP_S, _BACKOFF_BASE_S * 2 ** (attempt - 1))
    return backoff * (0.5 + 0.5 * jitter)


def request_payload(model: str, system: str, user: str) -> dict[str, Any]:
    """Messages API 요청 본문 — Haiku 5.5 기준.

    - ``temperature`` 는 보내지 않는다: Haiku 5.5 는 기본값이 아닌 값을 400 으로 거절한다.
    - ``thinking`` 은 끈다: Haiku 5.5 는 기본으로 생각하고, 400 토큰 상한을 생각이 다
      먹는다(swing-it 파일럿 2026-10-08: 500건 중 320건 빈 응답). 기본 effort(medium)
      에서는 ``disabled`` 가 허용된다.
    - system 은 ``cache_control`` 블록으로 보낸다. 모델이 읽는 텍스트는 평문과 같다.
      Haiku 5.5 의 최소 캐시 접두는 512 토큰이라 지금 ``_SYSTEM``(약 200자)은 실제로는
      캐시되지 않는다 — 오류는 없고, system 이 길어지면 그때부터 캐시된다.

    Args:
        model: Model id, e.g. ``DEFAULT_MODEL``.
        system: System prompt text.
        user: User prompt text.

    Returns:
        JSON body for ``POST /v1/messages``.
    """
    return {
        "model": model,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "max_tokens": _MAX_OUTPUT_TOKENS,
        "thinking": {"type": "disabled"},
        "messages": [{"role": "user", "content": user}],
    }


def response_text(body: dict[str, Any]) -> str:
    """응답에서 첫 ``text`` 블록의 텍스트. thinking 등 다른 블록은 건너뛴다(없으면 "").

    Args:
        body: Decoded Messages API response.

    Returns:
        Text of the first ``text`` content block, or "" if there is none.
    """
    for block in body.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text", ""))
    return ""


class AnthropicClient:
    """Minimal Anthropic Messages API client for article material-scoring.

    API key read from `ANTHROPIC_API_KEY` if not passed -- never logged.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        """Create the client and its ``httpx.AsyncClient`` (30 s timeout).

        Args:
            api_key: Anthropic API key; falls back to ``ANTHROPIC_API_KEY``.
            model: Model id sent with every request.
            sleep: Awaitable sleep used between transient-error retries.
            clock: Monotonic clock (seconds) for the retry budget.
            jitter: Source of numbers in [0, 1) for the backoff jitter.

        Raises:
            ExternalAPIError: If no API key is passed or set in the environment.
        """
        # Read at construction, only when no key is passed (as `os.environ.get` was).
        key = api_key or secret_value(AnthropicEnv().api_key)
        if not key:
            raise ExternalAPIError("ANTHROPIC_API_KEY not set")
        self._api_key = key
        self._model = model
        self._client = httpx.AsyncClient(timeout=_HTTP_TIMEOUT_S)
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def __aenter__(self) -> AnthropicClient:
        """Enter the async context.

        Returns:
            This client.
        """
        return self

    async def __aexit__(self, *exc: object) -> None:
        """Close the HTTP client on context exit; exceptions are not suppressed.

        Args:
            *exc: Exception type, value and traceback (all None on a clean exit).
        """
        await self.close()

    def _may_retry(
        self, attempt: int, started: float, delay: float, *, status: int | None, error: str
    ) -> bool:
        """Decide whether a transient failure gets another try, and log the decision.

        Only the status, the exception type name and timing are logged -- never
        the API key, the prompt or the response body.

        Args:
            attempt: 1-based number of the try that just failed.
            started: ``self._clock()`` reading taken before the first try.
            delay: Wait planned before the next try, seconds.
            status: HTTP status of the failed try, or None for a transport error.
            error: Exception type name.

        Returns:
            True if attempts remain and the wait fits the wall-clock budget.
        """
        elapsed = self._clock() - started
        if attempt >= _HTTP_MAX_ATTEMPTS:
            reason = "attempts"
        elif elapsed + delay > _HTTP_RETRY_BUDGET_S:
            reason = "budget"
        else:
            logger.warning(
                "anthropic_client: transient error, retrying",
                status=status,
                error=error,
                attempt=attempt,
                max_attempts=_HTTP_MAX_ATTEMPTS,
                delay_s=round(delay, 2),
                elapsed_s=round(elapsed, 2),
            )
            return True
        logger.warning(
            "anthropic_client: transient error, giving up",
            status=status,
            error=error,
            attempt=attempt,
            reason=reason,
            elapsed_s=round(elapsed, 2),
        )
        return False

    async def _complete(self, system: str, user: str) -> str:
        """Send one Messages API request, retrying transient failures.

        429, 529, 5xx except 501/505, timeouts and network errors are retried up
        to ``_HTTP_MAX_ATTEMPTS`` tries within ``_HTTP_RETRY_BUDGET_S`` seconds,
        waiting ``retry_delay()`` between tries. The request body is identical on
        every try. Other statuses raise at once.

        Args:
            system: System prompt text.
            user: User prompt text.

        Returns:
            Text of the first ``text`` block of the response ("" if none).

        Raises:
            httpx.HTTPStatusError: If the API answers with a non-retryable
                non-2xx status, or the last retryable one once retries run out.
            httpx.TransportError: The last timeout/network error once retries run
                out, or a non-retryable transport error at once.
        """
        payload = request_payload(self._model, system, user)
        started = self._clock()
        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._client.post(
                    _MESSAGES_URL,
                    headers={
                        "x-api-key": self._api_key,
                        "anthropic-version": _ANTHROPIC_VERSION,
                        "content-type": "application/json",
                    },
                    json=payload,
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if not is_retryable_status(status):
                    raise
                retry_after = exc.response.headers.get("retry-after")
                delay = retry_delay(attempt, retry_after, self._jitter())
                if not self._may_retry(
                    attempt, started, delay, status=status, error=type(exc).__name__
                ):
                    raise
            except _RETRYABLE_TRANSPORT_ERRORS as exc:
                delay = retry_delay(attempt, None, self._jitter())
                if not self._may_retry(
                    attempt, started, delay, status=None, error=type(exc).__name__
                ):
                    raise
            else:
                return response_text(response.json())
            await self._sleep(delay)

    async def score_article(
        self,
        *,
        code: str,
        name: str,
        market: str | None,
        sector: str | None,
        title: str,
        body: str,
        category: str | None,
        full_body: bool = False,
    ) -> ArticleFeatures:
        """Score one (article, company) pair, retrying on schema violations.

        Args:
            code: Six-digit KRX code.
            name: Company name.
            market: Market name, or None.
            sector: Sector name, or None.
            title: Article title.
            body: Dashboard summary, or the full body when ``full_body``.
            category: Toss category, or None.
            full_body: Use the v4 shadow prompt (full article body).

        Returns:
            The validated ``ArticleFeatures``.

        Raises:
            ArticleSchemaError: If all ``_MAX_RETRIES + 1`` responses violate the schema.
            httpx.HTTPStatusError: If the API answers with a non-retryable non-2xx status,
                or a transient one (429/529/5xx) persists past `_complete`'s retries.
            httpx.TransportError: If a timeout/network error persists past those retries.
        """
        system, user = build_prompt(
            code=code,
            name=name,
            market=market,
            sector=sector,
            title=title,
            body=body,
            category=category,
            full_body=full_body,
        )
        last_error: SchemaError | None = None
        for attempt in range(_MAX_RETRIES + 1):
            text = await self._complete(system, user)
            try:
                return parse_features(text)
            except SchemaError as exc:
                last_error = exc
                logger.warning(
                    "anthropic_client: schema violation, retrying",
                    attempt=attempt,
                    error=str(exc),
                )
        raise ArticleSchemaError(
            f"Article scoring failed schema validation after {_MAX_RETRIES + 1} attempts: {last_error}"
        ) from last_error
