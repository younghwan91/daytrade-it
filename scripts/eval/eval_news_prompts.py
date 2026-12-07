"""Score the news eval set with candidate prompts and measure against outcomes.

Reads data/eval/news_eval_set.jsonl (scripts/eval/build_news_eval_set.py),
asks Claude to judge each (article, ticker) pair under one or more prompt
variants, and reports how well each variant's BUY bucket separates
same-session excess returns.

Evaluation discipline:
- Split by trade day: dev = trade_day <= DEV_END, test = after. Pick
  variants/thresholds on dev only; look at test once for the final choice.
- The bar is NOT zero. Stocks tagged in Toss news beat that day's market
  median on average (attention effect), so a useful BUY bucket has to beat
  the all-articles mean in the same split ("lift").
- LLM outputs are cached per (variant, model, article, ticker), so reruns
  and new scoring rules over the same outputs cost nothing.

Usage:
  uv run python scripts/eval/eval_news_prompts.py --variants v1,v2,v3 --model claude-haiku-5-5

2026-09-13 평가는 Haiku 4.5(`claude-haiku-4-5-20251001`)로 돌았다. 2026-10-12 부터
Haiku 5.5 만 쓴다 — 4.5 캐시 파일은 `data/legacy/` 에 보관했다. 요청 모양은 운영
클라이언트(`anthropic_client.request_payload`)와 같다. 판정은 Message Batches 로 보낸다
(`anthropic_batch.run_message_batch`, AGENTS.md "Batch API 의무") — 미캐시 건만 한 배치로,
배치 id 는 캐시 옆 `<variant>__<model>.batches.jsonl` 원장에 남아 재실행이 이어받는다.
배치 결과의 요청별 `usage`(캐시 쓰기·읽기 토큰 포함)는 `<variant>__<model>.usage.jsonl` 에 남는다.

프롬프트 v5 (#24, 사전등록 docs/research/frozen/2026-12-08-prompt-v5-prereg.json):
  uv run python scripts/eval/eval_news_prompts.py --compare v2,v2r,v5 --model claude-haiku-5-5
`--compare base,retest,candidate` 는 세 변형을 배치로 판정한 뒤 결과 열(excess 등)을 읽지 않고
일치도·점수 분포·usage·사전등록 판정(`prompt_v5_verdict`)만 출력한다. v2r 은 v2 와 같은 요청 바이트의
재판정(같은 프롬프트로도 생기는 불일치의 바닥), v5 는 `anthropic_client.build_prompt_v5`.
Batch 크레딧을 쓰므로 사용자 승인 후에만 돌린다.
정정 1(`2026-12-08-prompt-v5-prereg-amend1.json`): 평가 집합 sha256 이 다르거나 이 실행의 원장에 없는
캐시 행이 있으면 배치 전에 멈춘다. API·JSON 추출 실패는 같은 실행에서 한 번 더 보내고 쌍마다 원장 기준
최대 2회(`MAX_ATTEMPTS_PER_KEY`), 값 범위 위반은 캐시되고 실패로 센다. A0 은 첫 배치 실패율, A5 는
양쪽 BUY 쌍의 surprise 일치(운영 진입 순서), A3 에 절대 하한 0.85.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics as st
from collections.abc import Callable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from scipy.stats import spearmanr

from daytrade_it.infrastructure.external.anthropic_batch import (
    BatchItemResult,
    BatchRequest,
    MessageBatchesAPI,
    ledger_attempts,
    run_message_batch,
)
from daytrade_it.infrastructure.external.anthropic_client import (
    SIGNAL_THRESHOLD,
    ArticleFeatures,
    SchemaError,
    build_prompt_v5,
    parse_features,
)

EVAL_SET = Path("data/eval/news_eval_set.jsonl")
CACHE_DIR = Path("data/eval/cache")
#: Most batches one (variant, model, pair) is ever sent in, counted from the batch ledger
#: (prompt v5 prereg amend1 failed_items): the first try plus one resend of an API or
#: JSON-extraction failure. Reruns that collect pending batches never exceed it.
MAX_ATTEMPTS_PER_KEY = 2
DEV_END = "2026-09-08"

MATERIAL_TYPES = "수주 / 실적 / 신약 / 증설 / 정책 / 테마 / 루머 / 지분 / 기타"

SYSTEM_V1 = """너는 한국 상장사 기사에서 고정 스키마 필드를 채우는 추출기다.

규칙:
- 주어진 텍스트에 적힌 내용만 쓴다. 배경지식으로 보충하지 않는다.
- 이 작업에 시세 판단은 포함되지 않는다. 스키마에 없는 것은 답하지 않는다.
- 근거가 없으면 가장 보수적인 값(unknown 또는 0)을 고른다.
- 출력은 JSON 객체 하나뿐이다. 코드펜스·설명·주석을 붙이지 않는다."""

USER_V1 = """다음은 종목코드 {code} 관련 기사다.

제목: {title}
본문: {body}
키워드: {category}

아래 7개 필드를 채운 JSON 객체 하나만 출력하라.

material_type: 재료 유형. 다음 중 하나 — {material_types}
persistence: 실적에 반영되는 지속성. one_off(일회성 사건) / multi_quarter(여러 분기에 걸쳐 반영) / structural(사업 구조가 바뀌는 수준)
specificity: 구체성. 0(방향만 언급) / 1(대상과 시기 중 하나만 명시) / 2(둘 다 있으나 금액 없음) / 3(금액·기간·상대방이 모두 명시)
freshness: 정보 신선도. new(처음 알려지는 내용) / follow_up(기존 건의 진행 경과) / repeat(이미 알려진 내용의 재보도)
sentiment_direction: 이 사안이 회사 사업에 미치는 방향. -1(부정) / 0(중립) / 1(긍정)
sentiment_strength: 그 방향의 강도. 0(거의 없음) / 1(작음) / 2(보통) / 3(큼)
scale_vs_size: 회사 규모(시가총액·매출) 대비 사안의 크기. unknown(판단 근거가 본문에 없음) / small / medium / large

출력 형식 예시:
{{"material_type":"수주","persistence":"multi_quarter","specificity":3,"freshness":"new","sentiment_direction":1,"sentiment_strength":2,"scale_vs_size":"medium"}}"""

SYSTEM_V2 = SYSTEM_V1

USER_V2 = """다음은 {name}({code}, {market}, 업종: {sector}) 관련으로 분류된 기사다.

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

SYSTEM_V3 = """너는 한국 주식 데이트레이더다. 뉴스 요약을 읽고, 이 기사를 본 직후 해당 종목에 들어갔을 때 그날 장 마감까지 시장 대비 어떻게 움직일지 판단한다.

규칙:
- 이미 주가에 반영된 뉴스(급등·상한가를 사후 보도, 재탕 기사)는 추가 상승 여지가 작거나 되돌림이 나올 수 있다는 점을 고려한다.
- 종목이 기사의 주인공이 아니면 반응이 거의 없다.
- 확신이 없으면 0 에 가깝게 답한다.
- 출력은 JSON 객체 하나뿐이다."""

USER_V3 = """종목: {name}({code}, {market}, 업종: {sector})
제목: {title}
본문(요약): {body}
분류: {category}

JSON 으로 답하라.
subject: main / partial / mention
reports_price_move: true / false (이미 일어난 주가 급변을 주로 보도하는가)
expected_reaction: -2(시장 대비 크게 약세) / -1 / 0 / 1 / 2(시장 대비 크게 강세)
conviction: 0(모르겠음) / 1 / 2 / 3(매우 확신)
reason: 한 문장

출력 형식 예시:
{{"subject":"main","reports_price_move":false,"expected_reaction":1,"conviction":2,"reason":"..."}}"""

#: v4 = v2's exact questions and fields; only the article text changes from
#: the ~300-char dashboard summary to the full body from Toss's detail API
#: (scripts/eval/fetch_toss_details.py), so the comparison isolates length.
USER_V4 = USER_V2.replace("본문(요약): {body}", "본문: {body}")

PROMPTS = {
    "v1": (SYSTEM_V1, USER_V1),
    "v2": (SYSTEM_V2, USER_V2),
    "v3": (SYSTEM_V3, USER_V3),
    "v4": (SYSTEM_V2, USER_V4),
    # v2 retest: byte-identical requests in a separate cache (prompt v5 prereg, #24).
    "v2r": (SYSTEM_V2, USER_V2),
}
#: Built by anthropic_client.build_prompt_v5 instead of a template here (one source).
PROMPT_V5 = "v5"

TOSS_DETAIL_DIR = Path("data/eval/toss_detail")
FULL_BODY_MAX_CHARS = 3000


def full_body(article_id: str) -> str | None:
    """Full article text from the cached Toss detail JSON, tags stripped."""
    path = TOSS_DETAIL_DIR / f"{article_id.replace(':', '_')}.json"
    if not path.exists():
        return None
    detail = json.loads(path.read_text(encoding="utf-8"))
    parts = [
        block.get("content") or ""
        for block in detail.get("content", [])
        if block.get("type") in ("summary", "sub_headline", "text")
    ]
    text = re.sub(r"<[^>]+>", "", "\n".join(p.strip() for p in parts if p.strip()))
    return text[:FULL_BODY_MAX_CHARS] or None


PERSIST = {"one_off": 0.0, "multi_quarter": 1.0, "structural": 2.0}
SCALE = {"unknown": 0.0, "small": 1.0, "medium": 2.0, "large": 3.0}
FRESH = {"repeat": 0.0, "follow_up": 1.0, "new": 2.0}


def extract_json(text: str) -> dict:
    start = text.find("{")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError(f"no json: {text[:100]}")


def v1_production_buy(j: dict) -> float:
    """Replicates the live pipeline: ArticleFeatures.to_sentiment() then
    SignalGenerator.generate_from_news() thresholds. Returns the signal
    confidence if a BUY news signal would be produced, else 0."""
    mag = (
        0.5 * PERSIST[j["persistence"]]
        + 0.3 * SCALE[j["scale_vs_size"]]
        + 0.2 * int(j["specificity"])
    ) / 2.5
    score = int(j["sentiment_direction"]) * (int(j["sentiment_strength"]) / 3) * (0.5 + 0.5 * mag)
    conf = 0.5 * int(j["specificity"]) / 3 + 0.5 * FRESH[j["freshness"]] / 2
    if score <= 0.15 or conf < 0.5:
        return 0.0
    sig_conf = conf * 0.7 + abs(score) * 0.3
    return sig_conf if sig_conf >= 0.5 else 0.0


def v2_score(j: dict, *, drop_mention: bool, drop_price_move: bool, use_surprise: bool) -> float:
    if drop_mention and j.get("subject") == "mention":
        return 0.0
    if drop_price_move and j.get("reports_price_move") in (True, "true"):
        return 0.0
    mag = (
        0.5 * PERSIST[j["persistence"]]
        + 0.3 * SCALE[j["scale_vs_size"]]
        + 0.2 * int(j["specificity"])
    ) / 2.5
    s = int(j["sentiment_direction"]) * (int(j["sentiment_strength"]) / 3) * (0.5 + 0.5 * mag)
    if use_surprise:
        s *= 0.5 + 0.25 * int(j.get("surprise", 0))
    if j.get("freshness") == "repeat":
        s *= 0.5
    return s


def v3_score(j: dict, *, drop_mention: bool, drop_price_move: bool) -> float:
    if drop_mention and j.get("subject") == "mention":
        return 0.0
    if drop_price_move and j.get("reports_price_move") in (True, "true"):
        return 0.0
    return int(j["expected_reaction"]) * (int(j["conviction"]) / 3)


RULES: dict[str, list[tuple[str, Callable[[dict], float], float]]] = {
    "v1": [("v1/pipeline", v1_production_buy, 0.0)],
    "v2": [
        (
            "v2/raw",
            lambda j: v2_score(j, drop_mention=False, drop_price_move=False, use_surprise=False),
            0.15,
        ),
        (
            "v2/-mention",
            lambda j: v2_score(j, drop_mention=True, drop_price_move=False, use_surprise=False),
            0.15,
        ),
        (
            "v2/-mention-pricemove",
            lambda j: v2_score(j, drop_mention=True, drop_price_move=True, use_surprise=False),
            0.15,
        ),
        (
            "v2/-mention-pricemove+surprise",
            lambda j: v2_score(j, drop_mention=True, drop_price_move=True, use_surprise=True),
            0.1,
        ),
    ],
    "v4": [
        (
            "v4/-mention (full body)",
            lambda j: v2_score(j, drop_mention=True, drop_price_move=False, use_surprise=False),
            0.15,
        ),
        (
            "v4/-mention-pricemove",
            lambda j: v2_score(j, drop_mention=True, drop_price_move=True, use_surprise=False),
            0.15,
        ),
    ],
    "v3": [
        ("v3/raw", lambda j: v3_score(j, drop_mention=False, drop_price_move=False), 0.3),
        (
            "v3/-mention-pricemove",
            lambda j: v3_score(j, drop_mention=True, drop_price_move=True),
            0.3,
        ),
    ],
}


@dataclass
class Scored:
    row: dict
    judgment: dict


def pair_key(r: dict) -> str:
    """Cache key of one (article, ticker) pair."""
    return f"{r['article_id']}|{r['ticker']}"


def usage_path(variant: str, model: str) -> Path:
    """Per-request usage log of one variant (next to its cache and batch ledger)."""
    return CACHE_DIR / f"{variant}__{model}.usage.jsonl"


def cache_path(variant: str, model: str) -> Path:
    """Judgment cache of one variant: one ``{key, judgment, batch_id}`` row per pair."""
    return CACHE_DIR / f"{variant}__{model}.jsonl"


def ledger_path(variant: str, model: str) -> Path:
    """Batch ledger of one variant (anthropic_batch.run_message_batch)."""
    return CACHE_DIR / f"{variant}__{model}.batches.jsonl"


def read_cache(path: Path) -> tuple[dict[str, dict], dict[str, str | None]]:
    """Judgments by pair key, and the batch that produced each (None on rows without one).

    Rows written before prompt v5 amend1 carry no ``batch_id``.
    """
    judgments: dict[str, dict] = {}
    origin: dict[str, str | None] = {}
    if path.exists():
        for line in path.open(encoding="utf-8"):
            if not line.strip():
                continue
            rec = json.loads(line)
            judgments[rec["key"]] = rec["judgment"]
            origin[rec["key"]] = rec.get("batch_id")
    return judgments, origin


def build_request(variant: str, r: dict) -> tuple[str, str]:
    """(system, user) for one eval row. v5 comes from the client module; the rest from PROMPTS."""
    body = r["summary"] or ""
    if variant == "v4":
        body = full_body(r["article_id"]) or body
    if variant == PROMPT_V5:
        return build_prompt_v5(
            code=r["ticker"],
            name=r["name"] or "-",
            market=r["market"],
            sector=r["sector"],
            title=r["title"] or "",
            body=body,
            category=r["category"],
        )
    system, user_tpl = PROMPTS[variant]
    user = user_tpl.format(
        code=r["ticker"],
        name=r["name"],
        market=r["market"],
        sector=r["sector"] or "-",
        title=r["title"],
        body=body,
        category=r["category"] or "",
        material_types=MATERIAL_TYPES,
    )
    return system, user


def judge_all(
    rows: list[dict], variant: str, model: str, *, api: MessageBatchesAPI | None = None
) -> list[Scored] | None:
    """Judge uncached pairs through Message Batches; None while a batch is still running.

    Batch ids go to a ledger next to the cache (``<variant>__<model>.batches.jsonl``) so
    a rerun resumes a running batch instead of paying again. Resend rule (prompt v5
    prereg amend1 ``failed_items``): an item that failed at the API or whose answer holds
    no JSON object is printed, left uncached and sent again in a second batch of the same
    call; an answer with a JSON object is cached even if its values break the schema
    (parse_features rejects it later; it is not resent). No pair is sent in more than
    ``MAX_ATTEMPTS_PER_KEY`` batches, counted from the ledger, so reruns cannot redraw
    it. Cache rows carry the ``batch_id`` that produced them.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = cache_path(variant, model)
    ledger_file = ledger_path(variant, model)
    cache, _origin = read_cache(cache_file)

    def store(results: list[BatchItemResult]) -> None:
        # Every collected item's usage is logged, cached or not: it was billed, and the
        # prompt-caching check (#24) reads cache_read_input_tokens from here.
        with usage_path(variant, model).open("a", encoding="utf-8") as u:
            for res in results:
                rec = {
                    "key": res.key,
                    "batch_id": res.batch_id,
                    "custom_id": res.custom_id,
                    "status": res.status,
                    "usage": res.usage,
                }
                u.write(json.dumps(rec, ensure_ascii=False) + "\n")
        with cache_file.open("a", encoding="utf-8") as f:
            for res in results:
                if res.key in cache:
                    continue
                if res.text is None:
                    print(f"FAILED {variant} {res.key}: {res.status} {res.error}")
                    continue
                try:
                    judgment = extract_json(res.text)
                except (ValueError, IndexError) as exc:
                    print(f"FAILED {variant} {res.key}: {exc}")
                    continue
                cache[res.key] = judgment
                rec = {"key": res.key, "judgment": judgment, "batch_id": res.batch_id}
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # Each round sends every uncached pair still under the cap; a round with nothing to
    # send ends the loop. Pairs inside a resumed open batch are skipped by
    # run_message_batch and become sendable in the next round if they failed there.
    for _round in range(2 * MAX_ATTEMPTS_PER_KEY):
        attempts = ledger_attempts(ledger_file)
        requests: list[BatchRequest] = []
        for r in rows:
            key = pair_key(r)
            if key in cache or len(attempts.get(key, ())) >= MAX_ATTEMPTS_PER_KEY:
                continue
            system, user = build_request(variant, r)
            requests.append(BatchRequest(key=key, system=system, user=user))
        if not requests:
            break
        summary = run_message_batch(
            requests, ledger_path=ledger_file, on_results=store, model=model, api=api
        )
        if summary.in_flight:
            print(
                f"[{variant}] {summary.in_flight} item(s) still in a running batch "
                f"({ledger_file}) -- rerun to collect them"
            )
            return None
    gave_up = sum(pair_key(r) not in cache for r in rows)
    if gave_up:
        print(
            f"[{variant}] {gave_up} pair(s) still failed after {MAX_ATTEMPTS_PER_KEY} "
            "attempts -- counted as failures, not resent"
        )
    return [Scored(r, cache[pair_key(r)]) for r in rows if pair_key(r) in cache]


# --- Prompt v5 comparison (prereg docs/research/frozen/2026-12-08-prompt-v5-prereg.json) ---
# Outcome-free: only judgments and usage are read, never excess/ret (no holdout is spent).

#: Rows of data/eval/news_eval_set.jsonl the 2026-09-13 eval used; --compare stops on any
#: other count before sending a batch (prereg data.rows).
EXPECTED_EVAL_ROWS = 209
#: sha256 of that file (prereg amend1 eval_set_hash); --compare stops on any other hash
#: before sending a batch.
EVAL_SET_SHA256 = (
    "1c9a3edf5daf5b264d99d7cd34d0b841541692f9775deed5266a64a97fcfc09f"  # pragma: allowlist secret
)

#: claude-haiku-5-5 Batch prices, USD per million tokens (standard $0.10 in / $0.50 out,
#: Batch 50 % off; 5-minute cache write 1.25x, cache read 0.1x of input). Source: Anthropic
#: pricing as cached 2026-11-03 -- re-check before the run (prereg cost_estimate.prices).
BATCH_USD_PER_MTOK = {
    "input_tokens": 0.05,
    "cache_creation_input_tokens": 0.0625,
    "cache_read_input_tokens": 0.005,
    "output_tokens": 0.25,
}

#: Adoption thresholds: prereg adoption_rule (A0-A4) as amended by amend1 (A3 floor, A5).
#: A unit test keeps them equal to amend1's ``constants``.
V5_SCHEMA_MARGIN = 0.02
V5_BUY_MARGIN = 0.03
V5_BUY_FLOOR = 0.90
V5_SIGN_MARGIN = 0.03
V5_SIGN_FLOOR = 0.85
V5_SUBJECT_MARGIN = 0.05
V5_SUBJECT_FLOOR = 0.85
V5_BUY_RATE_DIFF = 0.05
V5_MEAN_SCORE_DIFF = 0.05
V5_SPEARMAN_MARGIN = 0.05
#: A5: surprise orders live entries (auto_trader.rank_batch), so on pairs BUY in both arms
#: surprise must agree about as well as the retest does, and its mean must not drift.
V5_SURPRISE_MARGIN = 0.05
V5_SURPRISE_MEAN_DIFF = 0.1


def valid_features(judgments: dict[str, dict]) -> dict[str, ArticleFeatures]:
    """Judgments that pass the live parser (parse_features), by pair key."""
    out: dict[str, ArticleFeatures] = {}
    for key, judgment in judgments.items():
        try:
            out[key] = parse_features(judgment)
        except SchemaError:
            continue
    return out


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _is_buy(f: ArticleFeatures) -> bool:
    return f.score() > SIGNAL_THRESHOLD


def _spearman(a: list[float], b: list[float]) -> float:
    if len(set(a)) < 2 or len(set(b)) < 2:
        return float("nan")
    return float(spearmanr(a, b).statistic)


def agreement(
    base: dict[str, ArticleFeatures], other: dict[str, ArticleFeatures], keys: list[str]
) -> dict[str, Any]:
    """Agreement of two variants on the same pairs (prereg metrics)."""
    pairs = [(base[k], other[k]) for k in keys]

    def share(same: Callable[[ArticleFeatures, ArticleFeatures], bool]) -> float:
        return sum(same(a, b) for a, b in pairs) / len(pairs) if pairs else float("nan")

    # A5 (amend1): surprise on pairs BUY in both variants -- the order live enters them in.
    buy_both = [(a, b) for a, b in pairs if _is_buy(a) and _is_buy(b)]
    surprise_agree_buy = surprise_mean_diff_buy = float("nan")
    if buy_both:
        surprise_agree_buy = sum(a.surprise == b.surprise for a, b in buy_both) / len(buy_both)
        # other minus base, on the same pairs
        surprise_mean_diff_buy = st.mean(b.surprise for _, b in buy_both) - st.mean(
            a.surprise for a, _ in buy_both
        )
    return {
        "n": len(pairs),
        "n_buy_both": len(buy_both),
        "surprise_agree_buy": surprise_agree_buy,
        "surprise_mean_diff_buy": surprise_mean_diff_buy,
        # report only (amend1): pairs only one side would buy
        "buy_discordant": {
            "base_only": sum(_is_buy(a) and not _is_buy(b) for a, b in pairs),
            "other_only": sum(_is_buy(b) and not _is_buy(a) for a, b in pairs),
        },
        "buy_agree": share(lambda a, b: _is_buy(a) == _is_buy(b)),
        "sign_agree": share(lambda a, b: _sign(a.score()) == _sign(b.score())),
        "label_agree": share(lambda a, b: a.to_sentiment().label == b.to_sentiment().label),
        "subject_agree": share(lambda a, b: a.subject == b.subject),
        "field_agree": {
            f.name: share(lambda a, b, name=f.name: getattr(a, name) == getattr(b, name))
            for f in fields(ArticleFeatures)
        },
        "spearman": _spearman([a.score() for a, _ in pairs], [b.score() for _, b in pairs]),
    }


def distribution(features: dict[str, ArticleFeatures], keys: list[str]) -> dict[str, Any]:
    """Score distribution of one variant on the given pairs."""
    scores = sorted(features[k].score() for k in keys)
    if len(scores) < 2:
        return {"n": len(scores)}
    deciles = st.quantiles(scores, n=10, method="inclusive")
    return {
        "n": len(scores),
        "mean": st.mean(scores),
        "sd": st.pstdev(scores),
        "p10": deciles[0],
        "p50": st.median(scores),
        "p90": deciles[-1],
        "zero_share": sum(s == 0 for s in scores) / len(scores),
        "buy_share": sum(s > SIGNAL_THRESHOLD for s in scores) / len(scores),
    }


def first_batch_fail_rate(rows: list[dict], variant: str, model: str) -> float:
    """Share of pairs whose FIRST batch gave no judgment passing parse_features (amend1 A0).

    The first batch of a pair is the first ledger ``created`` row holding its key. It
    succeeded only if the cached judgment came from that batch (``batch_id``) and parses;
    an API failure, an answer without JSON, a value-range violation, or a judgment that
    only a resend produced all count as first-batch failures.
    """
    keys = [pair_key(r) for r in rows]
    if not keys:
        return float("nan")
    first = {key: ids[0] for key, ids in ledger_attempts(ledger_path(variant, model)).items()}
    judgments, origin = read_cache(cache_path(variant, model))
    passed = valid_features({k: judgments[k] for k in keys if k in judgments})
    ok = sum(
        1 for k in keys if k in passed and origin.get(k) is not None and origin[k] == first.get(k)
    )
    return 1 - ok / len(keys)


def foreign_cache_keys(variant: str, model: str) -> list[str]:
    """Cached pairs this variant's batch ledger does not account for (amend1 fresh_arms).

    A row without ``batch_id`` (older code) or with a batch id the ledger never created
    comes from another run; --compare refuses to mix it in.
    """
    judgments, origin = read_cache(cache_path(variant, model))
    known = {b for ids in ledger_attempts(ledger_path(variant, model)).values() for b in ids}
    return [k for k in judgments if origin.get(k) not in known]


def compare_variants(
    rows: list[dict],
    judged: dict[str, dict[str, dict]],
    base: str,
    retest: str,
    candidate: str,
    *,
    first_fail_rates: dict[str, float],
) -> dict[str, Any]:
    """Prereg comparison: schema failures, distributions and pairwise agreement.

    ``first_fail_rates`` (per arm, from :func:`first_batch_fail_rate`) is what A0
    judges (amend1); ``schema_fail_rate`` is the final rate after resends, reported only.
    """
    keys = [pair_key(r) for r in rows]
    arms = (base, retest, candidate)
    feats = {v: valid_features(judged.get(v, {})) for v in arms}
    common = [k for k in keys if all(k in feats[v] for v in arms)]
    return {
        "arms": {"base": base, "retest": retest, "candidate": candidate},
        "n_rows": len(keys),
        "n_valid": len(common),
        "first_batch_fail_rate": {v: first_fail_rates[v] for v in arms},
        "schema_fail_rate": {
            v: 1 - sum(k in feats[v] for k in keys) / len(keys) if keys else float("nan")
            for v in arms
        },
        "distribution": {v: distribution(feats[v], common) for v in arms},
        "pairs": {
            "candidate~base": agreement(feats[base], feats[candidate], common),
            "retest~base": agreement(feats[base], feats[retest], common),
            "candidate~retest": agreement(feats[retest], feats[candidate], common),
        },
    }


def usage_summary(path: Path) -> dict[str, Any]:
    """Token totals, cache writes/reads and Batch cost from one usage log.

    A batch collected twice (crash before its ledger row) logs its items twice; the
    last row per (batch_id, custom_id) counts.
    """
    latest: dict[tuple[str, str], dict] = {}
    if path.exists():
        for line in path.open(encoding="utf-8"):
            if line.strip():
                rec = json.loads(line)
                latest[(rec["batch_id"], rec["custom_id"])] = rec
    usages = [rec["usage"] for rec in latest.values() if rec.get("usage")]
    totals = {name: sum(u.get(name, 0) for u in usages) for name in BATCH_USD_PER_MTOK}
    reads = [u.get("cache_read_input_tokens", 0) for u in usages]
    writes = [u.get("cache_creation_input_tokens", 0) for u in usages]
    cost = sum(totals[name] * price for name, price in BATCH_USD_PER_MTOK.items()) / 1e6
    return {
        "requests": len(latest),
        "with_usage": len(usages),
        "n_cache_read": sum(x > 0 for x in reads),
        "n_cache_write": sum(x > 0 for x in writes),
        "max_cache_write_tokens": max(writes, default=0),
        **totals,
        "cost_usd_batch": round(cost, 4),
    }


def prompt_v5_verdict(report_: dict[str, Any], candidate_usage: dict[str, Any]) -> dict[str, Any]:
    """The prereg adoption rule (as amended by amend1): eligible / rejected / on_hold.

    eligible = A0-A5 and C1 pass (채택 자격); rejected = an A check fails (기각);
    on_hold = every A passes but C1 (cache hit) fails (보류). A0 judges first-batch
    failure rates; A5 fails when either arm pair has no pair BUY on both sides.
    """
    arms = report_["arms"]
    base, retest, cand = arms["base"], arms["retest"], arms["candidate"]
    fail = report_["first_batch_fail_rate"]
    dist = report_["distribution"]
    new = report_["pairs"]["candidate~base"]
    floor = report_["pairs"]["retest~base"]
    buy_ok = new["buy_agree"] >= max(floor["buy_agree"] - V5_BUY_MARGIN, V5_BUY_FLOOR)
    sign_ok = new["sign_agree"] >= max(floor["sign_agree"] - V5_SIGN_MARGIN, V5_SIGN_FLOOR)
    dist_ok = "mean" in dist[cand] and "mean" in dist[base]
    if dist_ok:
        buy_rate_gap = abs(dist[cand]["buy_share"] - dist[base]["buy_share"])
        mean_gap = abs(dist[cand]["mean"] - dist[base]["mean"])
        rho_ok = new["spearman"] >= floor["spearman"] - V5_SPEARMAN_MARGIN
        dist_ok = buy_rate_gap <= V5_BUY_RATE_DIFF and mean_gap <= V5_MEAN_SCORE_DIFF and rho_ok
    subject_ok = new["subject_agree"] >= max(
        floor["subject_agree"] - V5_SUBJECT_MARGIN, V5_SUBJECT_FLOOR
    )
    # NaN (no pair BUY on both sides) compares False, so A5 fails when it cannot be checked.
    surprise_ok = (
        new["surprise_agree_buy"] >= floor["surprise_agree_buy"] - V5_SURPRISE_MARGIN
        and abs(new["surprise_mean_diff_buy"]) <= V5_SURPRISE_MEAN_DIFF
    )
    checks = {
        "A0_schema": fail[cand] <= max(fail[base], fail[retest]) + V5_SCHEMA_MARGIN,
        "A1_buy": buy_ok,
        "A2_sign": sign_ok,
        "A3_subject": subject_ok,
        "A4_distribution": dist_ok,
        "A5_surprise": surprise_ok,
        "C1_cache": candidate_usage.get("n_cache_read", 0) >= 1,
    }
    a_pass = all(ok for name, ok in checks.items() if name.startswith("A"))
    if not a_pass:
        verdict = "rejected"
    elif checks["C1_cache"]:
        verdict = "eligible"
    else:
        verdict = "on_hold"
    return {"verdict": verdict, "checks": checks}


def run_compare(rows: list[dict], arms: list[str], model: str) -> None:
    """--compare: judge three arms through batches, then print the outcome-free report."""
    if len(arms) != 3:
        raise SystemExit("--compare takes base,retest,candidate (e.g. v2,v2r,v5)")
    if len(rows) != EXPECTED_EVAL_ROWS:
        raise SystemExit(
            f"{EVAL_SET} has {len(rows)} rows, prereg expects {EXPECTED_EVAL_ROWS} -- "
            "stop and ask (prompt v5 prereg data.rows); nothing was sent"
        )
    digest = hashlib.sha256(EVAL_SET.read_bytes()).hexdigest()
    if digest != EVAL_SET_SHA256:
        raise SystemExit(
            f"{EVAL_SET} sha256={digest}, prereg amend1 pins {EVAL_SET_SHA256} -- "
            "stop and ask (prompt v5 prereg amend1 eval_set_hash); nothing was sent"
        )
    print(f"eval set {EVAL_SET} rows={len(rows)} sha256={digest}")
    foreign = {v: n for v in arms if (n := len(foreign_cache_keys(v, model)))}
    if foreign:
        raise SystemExit(
            f"cache rows not produced by this run's batch ledgers: {foreign} -- every arm is "
            "judged fresh (prompt v5 prereg amend1 fresh_arms); nothing was sent"
        )
    judged: dict[str, dict[str, dict]] = {}
    for variant in arms:
        scored = judge_all(rows, variant, model)
        if scored is not None:
            judged[variant] = {pair_key(s.row): s.judgment for s in scored}
    if len(judged) < len(arms):
        print("some batches are still running -- rerun the same command to collect them")
        return
    base, retest, candidate = arms
    first_fail = {v: first_batch_fail_rate(rows, v, model) for v in arms}
    result = compare_variants(rows, judged, base, retest, candidate, first_fail_rates=first_fail)
    usage = {v: usage_summary(usage_path(v, model)) for v in arms}
    verdict = prompt_v5_verdict(result, usage[candidate])
    out = {"report": result, "usage": usage, "verdict": verdict}
    print(json.dumps(out, ensure_ascii=False, indent=1))


def boot_ci(vals: list[float], n: int = 2000) -> tuple[float, float]:
    rnd = random.Random(0)
    bs = sorted(st.mean(rnd.choices(vals, k=len(vals))) for _ in range(n))
    return bs[int(0.025 * n)], bs[int(0.975 * n)]


def report(label: str, scored: list[Scored], fn: Callable[[dict], float], thr: float) -> None:
    for split, keep in (
        ("dev", lambda r: r["trade_day"] <= DEV_END),
        ("test", lambda r: r["trade_day"] > DEV_END),
    ):
        s = [x for x in scored if keep(x.row)]
        if not s:
            continue
        scores, ex = [], []
        for x in s:
            try:
                scores.append(fn(x.judgment))
                ex.append(x.row["excess"])
            except (KeyError, ValueError, TypeError):
                continue
        base = st.mean(ex)
        buy = [e for sc, e in zip(scores, ex, strict=True) if sc > thr]
        rest = [e for sc, e in zip(scores, ex, strict=True) if sc <= thr]
        rho = spearmanr(scores, ex).statistic if len(set(scores)) > 1 else float("nan")
        if buy:
            lo, hi = boot_ci(buy)
            hit = sum(e > 0 for e in buy) / len(buy)
            print(
                f"  {label:34s} {split:4s} n={len(ex):3d} base={base:+.4f} | BUY n={len(buy):3d} "
                f"mean={st.mean(buy):+.4f} [{lo:+.4f},{hi:+.4f}] lift={st.mean(buy) - base:+.4f} "
                f"hit={hit:.0%} | rest={st.mean(rest) if rest else float('nan'):+.4f} | rho={rho:+.3f}"
            )
        else:
            print(
                f"  {label:34s} {split:4s} n={len(ex):3d} base={base:+.4f} | BUY n=0 | rho={rho:+.3f}"
            )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variants", default="v1,v2,v3")
    parser.add_argument("--model", default="claude-haiku-5-5")
    parser.add_argument(
        "--show-test", action="store_true", help="also print the held-out test split"
    )
    parser.add_argument(
        "--compare",
        default=None,
        help="base,retest,candidate (prompt v5 prereg: v2,v2r,v5) -- agreement, usage and "
        "verdict only; outcome columns are not read and --variants is ignored",
    )
    args = parser.parse_args()

    rows = [json.loads(line) for line in EVAL_SET.open(encoding="utf-8")]
    if args.compare:
        run_compare(rows, args.compare.split(","), args.model)
        return
    global DEV_END  # noqa: PLW0603
    for variant in args.variants.split(","):
        scored = judge_all(rows, variant, args.model)
        if scored is None:
            continue
        print(f"\n[{variant} / {args.model}] judged {len(scored)}/{len(rows)}")
        for label, fn, thr in RULES.get(variant, []):
            if args.show_test:
                report(label, scored, fn, thr)
            else:
                report(label, [x for x in scored if x.row["trade_day"] <= DEV_END], fn, thr)


if __name__ == "__main__":
    main()
