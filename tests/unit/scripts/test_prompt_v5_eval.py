"""Prompt v5 eval wiring (issue #24): batch requests, usage log, outcome-free comparison.

The HTTP layer is a fake (``httpx.MockTransport``); nothing reaches the network, and no
test reads real ``data/``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    build_prompt_v5,
    request_payload,
)
from tests.unit.infrastructure.fake_message_batches import FakeBatchServer, succeeded

EVAL_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts" / "eval"
sys.path.insert(0, str(EVAL_SCRIPTS))

import eval_news_prompts  # noqa: E402

_VALID = {
    "subject": "main",
    "reports_price_move": False,
    "material_type": "수주",
    "persistence": "multi_quarter",
    "specificity": 3,
    "freshness": "new",
    "surprise": 1,
    "sentiment_direction": 1,
    "sentiment_strength": 2,
    "scale_vs_size": "medium",
}
_BUY = _VALID  # score 0.6 > 0.15
_NEUTRAL = {**_VALID, "sentiment_direction": 0, "sentiment_strength": 0}
_BEAR = {**_VALID, "sentiment_direction": -1}
_MENTION = {**_VALID, "subject": "mention"}

_BASE_ROW = {"market": "KOSPI", "category": "공시", "trade_day": "2026-09-01"}


def _rows() -> list[dict[str, Any]]:
    return [
        {
            **_BASE_ROW,
            "article_id": "a1",
            "ticker": "005930",
            "name": "삼성전자",
            "sector": "전기전자",
            "title": "제목",
            "summary": "요약",
        },
        {
            **_BASE_ROW,
            "article_id": "a2",
            "ticker": "000660",
            "name": "SK하이닉스",
            "sector": None,
            "title": "제목2",
            "summary": None,
        },
    ]


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_v5_batch_requests_come_from_build_prompt_v5_and_log_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path)
    first = {"input_tokens": 60, "output_tokens": 70, "cache_creation_input_tokens": 1100}
    second = {"input_tokens": 55, "output_tokens": 65, "cache_read_input_tokens": 1100}
    usages = iter([first, second])  # handed out in request order
    answer = json.dumps(_VALID, ensure_ascii=False)
    server = FakeBatchServer(lambda _entry: succeeded(answer, usage=next(usages)))

    scored = eval_news_prompts.judge_all(_rows(), "v5", DEFAULT_MODEL, api=server.api())

    expected = [
        build_prompt_v5(
            code="005930",
            name="삼성전자",
            market="KOSPI",
            sector="전기전자",
            title="제목",
            body="요약",
            category="공시",
        ),
        build_prompt_v5(
            code="000660",
            name="SK하이닉스",
            market="KOSPI",
            sector=None,
            title="제목2",
            body="",
            category="공시",
        ),
    ]
    sent = [entry["params"] for entry in server.creates[0]["requests"]]
    assert sent == [request_payload(DEFAULT_MODEL, s, u) for s, u in expected]
    # One constant, cache-marked system prefix across the batch.
    assert {p["system"][0]["text"] for p in sent} == {expected[0][0]}
    assert all(p["system"][0]["cache_control"] == {"type": "ephemeral"} for p in sent)
    assert scored is not None and len(scored) == 2

    log = _jsonl(tmp_path / f"v5__{DEFAULT_MODEL}.usage.jsonl")
    assert [(r["key"], r["status"]) for r in log] == [
        ("a1|005930", "succeeded"),
        ("a2|000660", "succeeded"),
    ]
    assert log[1]["usage"]["cache_read_input_tokens"] == 1100

    summary = eval_news_prompts.usage_summary(tmp_path / f"v5__{DEFAULT_MODEL}.usage.jsonl")
    assert summary["requests"] == 2
    assert summary["n_cache_write"] == 1
    assert summary["n_cache_read"] == 1
    assert summary["max_cache_write_tokens"] == 1100
    assert summary["input_tokens"] == 115
    assert summary["output_tokens"] == 135
    expected_cost = (115 * 0.05 + 1100 * 0.0625 + 1100 * 0.005 + 135 * 0.25) / 1e6
    assert summary["cost_usd_batch"] == round(expected_cost, 4)


def test_v2r_sends_the_v2_request_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path)
    bodies: dict[str, list[dict[str, Any]]] = {}
    for variant in ("v2", "v2r"):
        server = FakeBatchServer(lambda _entry: succeeded("{}"))
        eval_news_prompts.judge_all(_rows(), variant, DEFAULT_MODEL, api=server.api())
        bodies[variant] = [e["params"] for e in server.creates[0]["requests"]]
    assert bodies["v2r"] == bodies["v2"]
    assert (tmp_path / f"v2r__{DEFAULT_MODEL}.jsonl").exists()


def _judged(base: list[dict], retest: list[dict], cand: list[dict]) -> dict[str, dict]:
    keys = [f"a{i}|00000{i}" for i in range(len(base))]
    return {
        "v2": dict(zip(keys, base, strict=True)),
        "v2r": dict(zip(keys, retest, strict=True)),
        "v5": dict(zip(keys, cand, strict=True)),
    }


def _key_rows(n: int) -> list[dict[str, Any]]:
    return [{"article_id": f"a{i}", "ticker": f"00000{i}"} for i in range(n)]


_PANEL = [_BUY, _BUY, _NEUTRAL, _BEAR, _MENTION, _BUY, _NEUTRAL, _BEAR]


def test_identical_judgments_are_eligible_only_with_a_cache_hit() -> None:
    judged = _judged(_PANEL, _PANEL, _PANEL)
    report = eval_news_prompts.compare_variants(_key_rows(len(_PANEL)), judged, "v2", "v2r", "v5")

    assert report["n_valid"] == len(_PANEL)
    pair = report["pairs"]["candidate~base"]
    assert pair["buy_agree"] == pair["sign_agree"] == pair["subject_agree"] == 1.0
    assert all(v == 1.0 for v in pair["field_agree"].values())
    assert report["distribution"]["v5"]["buy_share"] == pytest.approx(3 / 8)

    hit = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert hit["verdict"] == "eligible"
    assert all(hit["checks"].values())
    miss = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 0})
    assert miss["verdict"] == "on_hold"
    assert miss["checks"]["C1_cache"] is False


def test_flipped_buys_or_broken_schema_are_rejected() -> None:
    flipped = [_NEUTRAL if j is _BUY else j for j in _PANEL]
    report = eval_news_prompts.compare_variants(
        _key_rows(len(_PANEL)), _judged(_PANEL, _PANEL, flipped), "v2", "v2r", "v5"
    )
    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["verdict"] == "rejected"
    assert verdict["checks"]["A1_buy"] is False

    broken = [{"subject": "main"}, *_PANEL[1:]]  # one v5 answer fails parse_features
    report = eval_news_prompts.compare_variants(
        _key_rows(len(_PANEL)), _judged(_PANEL, _PANEL, broken), "v2", "v2r", "v5"
    )
    assert report["schema_fail_rate"]["v5"] == pytest.approx(1 / 8)
    assert report["n_valid"] == len(_PANEL) - 1
    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["checks"]["A0_schema"] is False
    assert verdict["verdict"] == "rejected"


def test_compare_refuses_an_unexpected_eval_set_before_any_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eval_set = tmp_path / "news_eval_set.jsonl"
    eval_set.write_text(json.dumps(_rows()[0], ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET", eval_set)
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path / "cache")

    def no_batches(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no batch may be sent")

    monkeypatch.setattr(eval_news_prompts, "judge_all", no_batches)
    monkeypatch.setattr(sys, "argv", ["eval_news_prompts.py", "--compare", "v2,v2r,v5"])
    with pytest.raises(SystemExit, match="prereg expects 209"):
        eval_news_prompts.main()
    assert not (tmp_path / "cache").exists()


def test_compare_mode_never_reads_outcome_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows without excess/ret/entry still run through compare: no outcome is read."""
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(eval_news_prompts, "EXPECTED_EVAL_ROWS", 2)
    eval_set = tmp_path / "news_eval_set.jsonl"
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in _rows())
    eval_set.write_text(text, encoding="utf-8")
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET", eval_set)
    answer = json.dumps(_VALID, ensure_ascii=False)
    usage = {"cache_read_input_tokens": 900}
    server = FakeBatchServer(lambda _entry: succeeded(answer, usage=usage))
    patched = _with_api(eval_news_prompts.judge_all, server)
    monkeypatch.setattr(eval_news_prompts, "judge_all", patched)

    eval_news_prompts.run_compare(_rows(), ["v2", "v2r", "v5"], DEFAULT_MODEL)

    assert len(server.creates) == 3
    for variant in ("v2", "v2r", "v5"):
        assert (tmp_path / f"{variant}__{DEFAULT_MODEL}.usage.jsonl").exists()


def _with_api(judge_all: Any, server: FakeBatchServer) -> Any:
    def call(rows: list[dict], variant: str, model: str) -> Any:
        return judge_all(rows, variant, model, api=server.api())

    return call
