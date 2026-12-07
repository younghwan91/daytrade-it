"""The re-judging and prompt-eval scripts judge through Message Batches only (issue #23).

AGENTS.md: re-judging and prompt evaluation must not be a synchronous ``/v1/messages``
loop. The scripts keep their cache keys and row formats; the HTTP layer here is a fake.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    build_prompt,
    parse_features,
    request_payload,
)
from tests.unit.infrastructure.fake_message_batches import FakeBatchServer, succeeded

EVAL_SCRIPTS = Path(__file__).resolve().parents[3] / "scripts" / "eval"
sys.path.insert(0, str(EVAL_SCRIPTS))

import build_replay_events  # noqa: E402
import eval_news_prompts  # noqa: E402

#: Anything that would send a synchronous Messages request from these scripts.
_SYNC_CALL_PATTERNS = (
    re.compile(r"score_article\("),
    re.compile(r"AnthropicClient\("),
    re.compile(r"messages\.create"),
    re.compile(r"\b_complete\("),
    re.compile(r"AsyncClient"),
    re.compile(r"/v1/messages(?!/batches)"),
)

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
_VALID_TEXT = json.dumps(_VALID, ensure_ascii=False)


def _user_text(entry: dict[str, Any]) -> str:
    return entry["params"]["messages"][0]["content"]


@pytest.mark.parametrize("script", ["eval_news_prompts.py", "build_replay_events.py"])
def test_script_has_no_synchronous_messages_call(script: str) -> None:
    source = (EVAL_SCRIPTS / script).read_text(encoding="utf-8")
    for pattern in _SYNC_CALL_PATTERNS:
        assert not pattern.search(source), f"{script}: sync call path {pattern.pattern!r}"
    assert "run_message_batch(" in source


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_build_replay_events_judge_rows_match_the_sync_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = tmp_path / "replay_v2.jsonl"
    monkeypatch.setattr(build_replay_events, "CACHE", cache)
    monkeypatch.setattr(build_replay_events, "LEDGER", tmp_path / "replay_v2.batches.jsonl")
    stocks = {
        "005930": SimpleNamespace(name="삼성전자", market="KOSPI", sector="전기전자"),
        "000660": SimpleNamespace(name="SK하이닉스", market="KOSPI", sector=None),
    }
    pairs = [
        {
            "live_id": "u1",
            "ticker": "005930",
            "title": "수주 공시",
            "summary": "요약",
            "content": "본문",
            "category": "공시",
        },
        {
            "live_id": "u2",
            "ticker": "000660",
            "title": "업계 동향",
            "summary": None,
            "content": "본문2",
            "category": None,
        },
    ]

    def answer(entry: dict[str, Any]) -> dict[str, Any]:
        if "SK하이닉스" in _user_text(entry):
            return succeeded("not json")  # schema violation -> skipped, left uncached
        return succeeded(_VALID_TEXT)

    server = FakeBatchServer(answer)
    judged, in_flight = build_replay_events.judge(pairs, stocks, api=server.api())

    # Request bodies are exactly what AnthropicClient.score_article would POST.
    sys1, user1 = build_prompt(
        code="005930",
        name="삼성전자",
        market="KOSPI",
        sector="전기전자",
        title="수주 공시",
        body="요약",
        category="공시",
    )
    sys2, user2 = build_prompt(
        code="000660",
        name="SK하이닉스",
        market="KOSPI",
        sector=None,
        title="업계 동향",
        body="본문2",
        category=None,
    )
    assert len(server.creates) == 1
    assert [e["params"] for e in server.creates[0]["requests"]] == [
        request_payload(DEFAULT_MODEL, sys1, user1),
        request_payload(DEFAULT_MODEL, sys2, user2),
    ]

    # Same parser and row format as the synchronous score_article path.
    features = parse_features(_VALID_TEXT)
    expected = {**asdict(features), "score": features.score()}
    assert in_flight == 0
    assert judged == {"u1|005930": expected}
    assert _jsonl(cache) == [{"key": "u1|005930", "v2": expected}]

    # The failed pair goes out again on the next run; the cached one does not.
    judged, in_flight = build_replay_events.judge(pairs, stocks, api=server.api())
    assert len(server.creates) == 2
    assert [_user_text(e) for e in server.creates[1]["requests"]] == [user2]
    assert in_flight == 0


def test_eval_judge_all_batches_only_uncached_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(eval_news_prompts, "CACHE_DIR", tmp_path)
    cache = tmp_path / f"v2__{DEFAULT_MODEL}.jsonl"
    cache.write_text(
        json.dumps({"key": "a2|000660", "judgment": {"cached": True}}) + "\n", encoding="utf-8"
    )
    base = {"market": "KOSPI", "category": "공시", "trade_day": "2026-09-01", "excess": 0.0}
    rows = [
        {
            **base,
            "article_id": "a1",
            "ticker": "005930",
            "name": "삼성전자",
            "sector": "전기전자",
            "title": "제목",
            "summary": "요약",
        },
        {
            **base,
            "article_id": "a2",
            "ticker": "000660",
            "name": "SK하이닉스",
            "sector": None,
            "title": "제목2",
            "summary": None,
        },
    ]
    server = FakeBatchServer(lambda _entry: succeeded('```json\n{"subject": "main"}\n```'))

    scored = eval_news_prompts.judge_all(rows, "v2", DEFAULT_MODEL, api=server.api())

    user = eval_news_prompts.USER_V2.format(
        code="005930",
        name="삼성전자",
        market="KOSPI",
        sector="전기전자",
        title="제목",
        body="요약",
        category="공시",
        material_types=eval_news_prompts.MATERIAL_TYPES,
    )
    assert len(server.creates) == 1
    assert server.creates[0]["requests"] == [
        {
            "custom_id": "r0",
            "params": request_payload(DEFAULT_MODEL, eval_news_prompts.SYSTEM_V2, user),
        }
    ]
    assert scored is not None
    assert [(s.row["article_id"], s.judgment) for s in scored] == [
        ("a1", {"subject": "main"}),
        ("a2", {"cached": True}),
    ]
    # Rows gain the producing batch id (prompt v5 prereg amend1); old rows still read.
    assert _jsonl(cache)[-1] == {
        "key": "a1|005930",
        "judgment": {"subject": "main"},
        "batch_id": "msgbatch_1",
    }
