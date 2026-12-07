"""Prompt v5 eval wiring (issue #24): batch requests, usage log, outcome-free comparison.

The HTTP layer is a fake (``httpx.MockTransport``); nothing reaches the network, and no
test reads real ``data/``.
"""

from __future__ import annotations

import hashlib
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


def _compare(n: int, judged: dict[str, dict], *, v5_first_fail: float = 0.0) -> dict[str, Any]:
    first_fail = {"v2": 0.0, "v2r": 0.0, "v5": v5_first_fail}
    return eval_news_prompts.compare_variants(
        _key_rows(n), judged, "v2", "v2r", "v5", first_fail_rates=first_fail
    )


def test_identical_judgments_are_eligible_only_with_a_cache_hit() -> None:
    judged = _judged(_PANEL, _PANEL, _PANEL)
    report = _compare(len(_PANEL), judged)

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
    report = _compare(len(_PANEL), _judged(_PANEL, _PANEL, flipped))
    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["verdict"] == "rejected"
    assert verdict["checks"]["A1_buy"] is False

    broken = [{"subject": "main"}, *_PANEL[1:]]  # one v5 answer fails parse_features
    # A0 judges the first-batch failure rate (amend1); here v5 failed one pair at first.
    report = _compare(len(_PANEL), _judged(_PANEL, _PANEL, broken), v5_first_fail=1 / 8)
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
    digest = hashlib.sha256(eval_set.read_bytes()).hexdigest()
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET_SHA256", digest)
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


# --- prereg amend1 (docs/research/frozen/2026-12-08-prompt-v5-prereg-amend1.json) ---

AMEND1 = (
    Path(__file__).resolve().parents[3]
    / "docs/research/frozen/2026-12-08-prompt-v5-prereg-amend1.json"
)


def test_code_constants_equal_the_amend1_constants() -> None:
    constants = json.loads(AMEND1.read_text(encoding="utf-8"))["constants"]
    assert constants  # the block exists and is not empty
    for name, value in constants.items():
        assert getattr(eval_news_prompts, name) == value, name


def test_surprise_drift_on_buy_pairs_fails_a5_only() -> None:
    """Live entry order is (-surprise, -score): a surprise shift on BUYs rejects v5 (A5)."""
    shifted = [{**j, "surprise": 2} if j is _BUY else j for j in _PANEL]
    report = _compare(len(_PANEL), _judged(_PANEL, _PANEL, shifted))
    pair = report["pairs"]["candidate~base"]
    assert pair["n_buy_both"] == 3
    assert pair["surprise_agree_buy"] == 0.0
    assert pair["surprise_mean_diff_buy"] == pytest.approx(1.0)
    assert report["pairs"]["retest~base"]["surprise_agree_buy"] == 1.0

    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["verdict"] == "rejected"
    assert verdict["checks"]["A5_surprise"] is False
    others = {k: v for k, v in verdict["checks"].items() if k != "A5_surprise"}
    assert all(others.values())  # score() ignores surprise: A0-A4 and C1 still pass


def test_a5_fails_when_no_pair_is_buy_on_both_sides() -> None:
    no_buy = [_NEUTRAL if j is _BUY else j for j in _PANEL]
    report = _compare(len(_PANEL), _judged(no_buy, no_buy, no_buy))
    assert report["pairs"]["candidate~base"]["n_buy_both"] == 0
    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["checks"]["A5_surprise"] is False
    assert verdict["verdict"] == "rejected"


def test_a3_has_an_absolute_subject_floor() -> None:
    """Retest and v5 both move 2 of 8 subjects (0.75): within the margin, under 0.85."""
    moved = [{**j, "subject": "partial"} if i < 2 else j for i, j in enumerate(_PANEL)]
    report = _compare(len(_PANEL), _judged(_PANEL, moved, moved))
    assert report["pairs"]["candidate~base"]["subject_agree"] == 0.75
    assert report["pairs"]["retest~base"]["subject_agree"] == 0.75
    verdict = eval_news_prompts.prompt_v5_verdict(report, {"n_cache_read": 5})
    assert verdict["checks"]["A3_subject"] is False
    others = {k: v for k, v in verdict["checks"].items() if k != "A3_subject"}
    assert all(others.values())


def test_discordant_buy_pairs_are_reported() -> None:
    flipped = [_NEUTRAL if i == 0 else j for i, j in enumerate(_PANEL)]
    report = _compare(len(_PANEL), _judged(_PANEL, _PANEL, flipped))
    assert report["pairs"]["candidate~base"]["buy_discordant"] == {
        "base_only": 1,
        "other_only": 0,
    }
    assert report["pairs"]["retest~base"]["buy_discordant"] == {"base_only": 0, "other_only": 0}


def test_a0_uses_the_first_batch_failure_rate() -> None:
    """A resend that fixes the final rate does not rescue a bad first batch (amend1 A0)."""
    judged = _judged(_PANEL, _PANEL, _PANEL)
    at_margin = _compare(len(_PANEL), judged, v5_first_fail=0.02)
    checks = eval_news_prompts.prompt_v5_verdict(at_margin, {"n_cache_read": 5})["checks"]
    assert checks["A0_schema"] is True
    late = _compare(len(_PANEL), judged, v5_first_fail=0.25)
    assert late["schema_fail_rate"]["v5"] == 0.0
    verdict = eval_news_prompts.prompt_v5_verdict(late, {"n_cache_read": 5})
    assert verdict["checks"]["A0_schema"] is False
    assert verdict["verdict"] == "rejected"


_ERRORED = {"type": "errored", "error": {"type": "error", "error": {"type": "overloaded_error"}}}


def _titled_rows(*titles: str) -> list[dict[str, Any]]:
    return [
        {
            **_BASE_ROW,
            "article_id": f"a-{t}",
            "ticker": "005930",
            "name": "삼성전자",
            "sector": "전기전자",
            "title": f"T-{t}",
            "summary": "요약",
        }
        for t in titles
    ]


def _title_of(entry: dict[str, Any]) -> str:
    user = entry["params"]["messages"][0]["content"]
    return next(line for line in user.splitlines() if line.startswith("제목: T-"))[
        len("제목: T-") :
    ]


def test_resend_rule_and_attempt_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """amend1 failed_items: API and no-JSON failures resent once; range violations cached."""
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path)
    out_of_range = json.dumps({**_VALID, "specificity": 9}, ensure_ascii=False)
    sent_count: dict[str, int] = {}

    def answer(entry: dict[str, Any]) -> dict[str, Any]:
        title = _title_of(entry)
        sent_count[title] = sent_count.get(title, 0) + 1
        if title == "ok":
            return succeeded(json.dumps(_VALID, ensure_ascii=False))
        if title == "range":
            return succeeded(out_of_range)
        if title == "nojson":
            return succeeded("no json here")
        if title == "late" and sent_count[title] > 1:  # fails first, succeeds on resend
            return succeeded(json.dumps(_VALID, ensure_ascii=False))
        return _ERRORED  # "err" always fails, "late" fails the first time

    rows = _titled_rows("ok", "err", "nojson", "range", "late")
    server = FakeBatchServer(answer)
    scored = eval_news_prompts.judge_all(rows, "v5", DEFAULT_MODEL, api=server.api())

    sent = [[_title_of(e) for e in create["requests"]] for create in server.creates]
    assert sent == [["ok", "err", "nojson", "range", "late"], ["err", "nojson", "late"]]
    assert scored is not None
    assert {s.row["title"] for s in scored} == {"T-ok", "T-range", "T-late"}

    ledger = tmp_path / f"v5__{DEFAULT_MODEL}.batches.jsonl"
    attempts = eval_news_prompts.ledger_attempts(ledger)
    assert len(attempts["a-err|005930"]) == 2  # MAX_ATTEMPTS_PER_KEY
    assert len(attempts["a-range|005930"]) == 1  # cached, never resent

    cache = _jsonl(tmp_path / f"v5__{DEFAULT_MODEL}.jsonl")
    assert {r["key"]: r["batch_id"] for r in cache} == {
        "a-ok|005930": "msgbatch_1",
        "a-range|005930": "msgbatch_1",
        "a-late|005930": "msgbatch_2",
    }

    # A rerun (e.g. to collect a pending batch) never sends a capped pair again.
    again = eval_news_prompts.judge_all(rows, "v5", DEFAULT_MODEL, api=server.api())
    assert len(server.creates) == 2
    assert again is not None and len(again) == 3

    # First batch: only "ok" gave a judgment that passes parse_features.
    rate = eval_news_prompts.first_batch_fail_rate(rows, "v5", DEFAULT_MODEL)
    assert rate == pytest.approx(4 / 5)


def _write_eval_set(path: Path, rows: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8")


def _forbid_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_batches(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("no batch may be sent")

    monkeypatch.setattr(eval_news_prompts, "judge_all", no_batches)


def test_compare_refuses_an_eval_set_with_another_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eval_set = tmp_path / "news_eval_set.jsonl"
    _write_eval_set(eval_set, _rows())
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET", eval_set)
    monkeypatch.setattr(eval_news_prompts, "EXPECTED_EVAL_ROWS", 2)
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path / "cache")
    _forbid_batches(monkeypatch)

    with pytest.raises(SystemExit, match="eval_set_hash"):
        eval_news_prompts.run_compare(_rows(), ["v2", "v2r", "v5"], DEFAULT_MODEL)
    assert not (tmp_path / "cache").exists()


def test_compare_refuses_a_cache_its_ledger_did_not_produce(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    eval_set = tmp_path / "news_eval_set.jsonl"
    _write_eval_set(eval_set, _rows())
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET", eval_set)
    monkeypatch.setattr(eval_news_prompts, "EXPECTED_EVAL_ROWS", 2)
    digest = hashlib.sha256(eval_set.read_bytes()).hexdigest()
    monkeypatch.setattr(eval_news_prompts, "EVAL_SET_SHA256", digest)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", cache_dir)
    # An old-format row (no batch_id) as an earlier, non-ledger run would have left.
    old = {"key": "a1|005930", "judgment": _VALID}
    (cache_dir / f"v2__{DEFAULT_MODEL}.jsonl").write_text(
        json.dumps(old, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    _forbid_batches(monkeypatch)

    with pytest.raises(SystemExit, match="fresh_arms"):
        eval_news_prompts.run_compare(_rows(), ["v2", "v2r", "v5"], DEFAULT_MODEL)
