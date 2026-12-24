"""anthropic_batch: submit -> poll -> results mapping, partial failures, ledger resume.

The HTTP layer is a fake (``httpx.MockTransport``); nothing reaches the network.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from daytrade_it.infrastructure.external.anthropic_batch import (
    BATCH_POLL_INTERVAL_S,
    BatchItemResult,
    BatchRequest,
    BatchSubmitError,
    batch_request_body,
    ledger_attempts,
    run_message_batch,
)
from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    build_prompt,
    request_payload,
)
from daytrade_it.shared.jsonl import read_jsonl
from tests.unit.infrastructure.fake_message_batches import FakeBatchServer, FakeTime, succeeded


def _echo(entry: dict[str, Any]) -> dict[str, Any]:
    """Answer each item with its own user text, so the mapping can be checked."""
    return succeeded("answer:" + entry["params"]["messages"][0]["content"])


def _requests(*keys: str) -> list[BatchRequest]:
    return [BatchRequest(key=k, system="SYS", user=f"user {k}") for k in keys]


class _Sink:
    def __init__(self) -> None:
        self.calls: list[list[BatchItemResult]] = []

    def __call__(self, results: list[BatchItemResult]) -> None:
        self.calls.append(results)

    @property
    def by_key(self) -> dict[str, BatchItemResult]:
        return {r.key: r for call in self.calls for r in call}


def _ledger(path: Path) -> list[dict[str, Any]]:
    return read_jsonl(path).rows


def test_submit_poll_and_map_results_by_custom_id(tmp_path: Path) -> None:
    server = FakeBatchServer(_echo, polls_before_end=2)
    fake_time = FakeTime()
    sink = _Sink()
    ledger = tmp_path / "cache" / "v2.batches.jsonl"
    # Keys hold characters custom_id may not ("|", ":"), so the helper must map them.
    summary = run_message_batch(
        _requests("a:1|005930", "b:2|000660"),
        ledger_path=ledger,
        on_results=sink,
        api=server.api(),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )

    assert len(server.creates) == 1
    assert fake_time.sleeps == [BATCH_POLL_INTERVAL_S, BATCH_POLL_INTERVAL_S]
    assert summary.new_batch_id == "msgbatch_1"
    assert summary.submitted == 2
    assert summary.succeeded == 2
    assert summary.failed == []
    assert summary.in_flight == 0
    assert sink.by_key["a:1|005930"].text == "answer:user a:1|005930"
    assert sink.by_key["b:2|000660"].text == "answer:user b:2|000660"
    assert all(r.status == "succeeded" and r.error is None for r in sink.by_key.values())

    rows = _ledger(ledger)
    assert [r["event"] for r in rows] == ["created", "collected"]
    assert rows[0]["batch_id"] == "msgbatch_1"
    assert rows[0]["model"] == DEFAULT_MODEL
    assert rows[0]["items"] == {"r0": "a:1|005930", "r1": "b:2|000660"}
    assert rows[1]["succeeded"] == 2
    assert rows[1]["failed"] == []


def test_request_body_is_the_sync_request_payload(tmp_path: Path) -> None:
    """Batch params == the body AnthropicClient._complete POSTs for the same prompt."""
    system, user = build_prompt(
        code="005930",
        name="삼성전자",
        market="KOSPI",
        sector="전기전자",
        title="수주 공시",
        body="요약",
        category="공시",
    )
    server = FakeBatchServer(_echo)
    run_message_batch(
        [BatchRequest(key="k", system=system, user=user)],
        ledger_path=tmp_path / "l.jsonl",
        on_results=_Sink(),
        api=server.api(),
        sleep=FakeTime().sleep,
    )

    sent = server.creates[0]["requests"]
    assert sent == [{"custom_id": "r0", "params": request_payload(DEFAULT_MODEL, system, user)}]
    params = sent[0]["params"]
    assert params["model"] == "claude-haiku-5-5"
    assert params["thinking"] == {"type": "disabled"}
    assert "temperature" not in params
    assert params["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert batch_request_body("r0", DEFAULT_MODEL, BatchRequest("k", system, user)) == sent[0]


def test_partial_failures_are_recorded_per_item_without_raising(tmp_path: Path) -> None:
    def answer(entry: dict[str, Any]) -> dict[str, Any] | None:
        user = entry["params"]["messages"][0]["content"]
        if user.endswith("bad"):
            return {
                "type": "errored",
                "error": {"type": "error", "error": {"type": "overloaded_error", "message": "x"}},
            }
        if user.endswith("late"):
            return {"type": "expired"}
        if user.endswith("gone"):
            return None  # not in the results file at all
        return succeeded("{}")

    server = FakeBatchServer(answer)
    sink = _Sink()
    ledger = tmp_path / "l.jsonl"
    summary = run_message_batch(
        _requests("ok", "bad", "late", "gone"),
        ledger_path=ledger,
        on_results=sink,
        api=server.api(),
        sleep=FakeTime().sleep,
    )

    assert summary.succeeded == 1
    assert {r.key: r.status for r in summary.failed} == {
        "bad": "errored",
        "late": "expired",
        "gone": "missing",
    }
    assert sink.by_key["ok"].text == "{}"
    assert sink.by_key["bad"].text is None
    assert sink.by_key["bad"].error == "overloaded_error: x"
    collected = _ledger(ledger)[-1]
    assert collected["event"] == "collected"
    assert collected["succeeded"] == 1
    assert {f["key"]: f["status"] for f in collected["failed"]} == {
        "bad": "errored",
        "late": "expired",
        "gone": "missing",
    }


def test_rerun_resumes_the_ledger_batch_without_a_second_create(tmp_path: Path) -> None:
    server = FakeBatchServer(_echo, polls_before_end=10**9)  # never ends during run 1
    ledger = tmp_path / "l.jsonl"
    fake_time = FakeTime()
    first = run_message_batch(
        _requests("a", "b"),
        ledger_path=ledger,
        on_results=_Sink(),
        api=server.api(),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
        poll_interval_s=10.0,
        poll_timeout_s=30.0,
    )
    assert first.in_flight == 2
    assert first.succeeded == 0
    assert len(server.creates) == 1
    assert [r["event"] for r in _ledger(ledger)] == ["created"]

    server.polls_before_end = 0  # the batch has ended by the time of run 2
    sink = _Sink()
    second = run_message_batch(
        _requests("a", "b"),
        ledger_path=ledger,
        on_results=sink,
        api=server.api(),
        sleep=FakeTime().sleep,
    )
    assert len(server.creates) == 1  # no second create
    assert second.resumed_batches == 1
    assert second.new_batch_id is None
    assert (second.succeeded, second.in_flight) == (2, 0)
    assert set(sink.by_key) == {"a", "b"}
    assert [r["event"] for r in _ledger(ledger)] == ["created", "collected"]

    # Run 3: nothing open, everything was handed back -- no API call at all.
    calls = len(server.requests)
    third = run_message_batch([], ledger_path=ledger, on_results=_Sink(), api=server.api())
    assert third.submitted == 0
    assert len(server.requests) == calls


def test_resume_then_submit_only_keys_outside_open_batches(tmp_path: Path) -> None:
    server = FakeBatchServer(_echo)
    server.add_batch("msgbatch_old", [batch_request_body("r0", DEFAULT_MODEL, _requests("a")[0])])
    ledger = tmp_path / "l.jsonl"
    ledger.write_text(
        json.dumps({"event": "created", "batch_id": "msgbatch_old", "items": {"r0": "a"}}) + "\n",
        encoding="utf-8",
    )
    sink = _Sink()
    summary = run_message_batch(
        _requests("a", "b", "b"),
        ledger_path=ledger,
        on_results=sink,
        api=server.api(),
        sleep=FakeTime().sleep,
    )
    assert len(server.creates) == 1
    assert [e["custom_id"] for e in server.creates[0]["requests"]] == ["r0"]
    assert server.creates[0]["requests"][0]["params"]["messages"][0]["content"] == "user b"
    assert summary.resumed_batches == 1
    assert summary.submitted == 1
    assert set(sink.by_key) == {"a", "b"}
    events = [(r["event"], r["batch_id"]) for r in _ledger(ledger)]
    assert events == [
        ("created", "msgbatch_old"),
        ("collected", "msgbatch_old"),
        ("created", "msgbatch_1"),
        ("collected", "msgbatch_1"),
    ]


def test_create_failure_is_not_retried_and_not_recorded(tmp_path: Path) -> None:
    server = FakeBatchServer(_echo, create_status=500)
    ledger = tmp_path / "l.jsonl"
    with pytest.raises(BatchSubmitError):
        run_message_batch(
            _requests("a"),
            ledger_path=ledger,
            on_results=_Sink(),
            api=server.api(),
            sleep=FakeTime().sleep,
        )
    assert len(server.creates) == 1
    assert not ledger.exists() or _ledger(ledger) == []


def test_transient_status_read_error_keeps_polling(tmp_path: Path) -> None:
    server = FakeBatchServer(_echo, retrieve_errors=2)
    fake_time = FakeTime()
    sink = _Sink()
    summary = run_message_batch(
        _requests("a"),
        ledger_path=tmp_path / "l.jsonl",
        on_results=sink,
        api=server.api(),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )
    assert summary.succeeded == 1
    assert len(fake_time.sleeps) == 2
    assert sink.by_key["a"].text == "answer:user a"


def test_no_work_needs_no_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    summary = run_message_batch([], ledger_path=tmp_path / "l.jsonl", on_results=_Sink())
    assert summary.submitted == 0
    assert not (tmp_path / "l.jsonl").exists()


def test_succeeded_items_carry_the_usage_counts(tmp_path: Path) -> None:
    """Issue #24: cache hits are read from each item's usage, so the helper keeps it."""
    usage = {
        "input_tokens": 120,
        "output_tokens": 80,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 900,
        "cache_creation": {"ephemeral_5m_input_tokens": 0},  # nested: dropped
        "service_tier": "batch",  # not a count: dropped
    }

    def answer(entry: dict[str, Any]) -> dict[str, Any]:
        user = entry["params"]["messages"][0]["content"]
        if user.endswith("bare"):
            return succeeded("{}")  # no usage object at all
        if user.endswith("bad"):
            return {"type": "errored", "error": {"type": "error", "error": {"type": "x"}}}
        return succeeded("{}", usage=usage)

    sink = _Sink()
    run_message_batch(
        _requests("ok", "bare", "bad"),
        ledger_path=tmp_path / "l.jsonl",
        on_results=sink,
        api=FakeBatchServer(answer).api(),
        sleep=FakeTime().sleep,
    )

    assert sink.by_key["ok"].usage == {
        "input_tokens": 120,
        "output_tokens": 80,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 900,
    }
    assert sink.by_key["bare"].usage is None
    assert sink.by_key["bad"].usage is None
    assert sink.by_key["bad"].text is None


def test_ledger_attempts_lists_every_batch_a_key_was_sent_in(tmp_path: Path) -> None:
    """Prompt v5 amend1: resends are capped by counting the ledger's created rows."""
    ledger = tmp_path / "l.jsonl"
    assert ledger_attempts(ledger) == {}

    def answer(entry: dict[str, Any]) -> dict[str, Any]:
        user = entry["params"]["messages"][0]["content"]
        if user.endswith("bad"):
            return {"type": "errored", "error": {"type": "error", "error": {"type": "x"}}}
        return succeeded("{}")

    server = FakeBatchServer(answer)
    for keys in (("ok", "bad"), ("bad",)):
        run_message_batch(
            _requests(*keys),
            ledger_path=ledger,
            on_results=_Sink(),
            api=server.api(),
            sleep=FakeTime().sleep,
        )

    assert ledger_attempts(ledger) == {
        "ok": ["msgbatch_1"],
        "bad": ["msgbatch_1", "msgbatch_2"],
    }


def test_archived_batch_is_closed_and_its_items_are_sent_again_next_run(tmp_path: Path) -> None:
    ledger = tmp_path / "l.jsonl"
    created = {"event": "created", "batch_id": "old", "items": {"r0": "a"}}
    ledger.write_text(json.dumps(created) + "\n", encoding="utf-8")
    server = FakeBatchServer(_echo, archived=True)
    server.add_batch("old", [])
    fake_time = FakeTime()

    def run(server: FakeBatchServer, sink: _Sink) -> Any:
        return run_message_batch(
            _requests("a"),
            ledger_path=ledger,
            on_results=sink,
            api=server.api(),
            sleep=fake_time.sleep,
            clock=fake_time.clock,
        )

    lost = _Sink()
    summary = run(server, lost)
    assert (summary.in_flight, fake_time.sleeps) == (0, [])
    assert lost.by_key["a"].text is None

    again = _Sink()
    assert run(FakeBatchServer(_echo), again).submitted == 1
    assert again.by_key["a"].text == "answer:user a"


def test_unicode_line_separators_inside_an_answer_do_not_cut_the_row(tmp_path: Path) -> None:
    text = "one\u2028two\u2029three\u0085four"
    sink = _Sink()
    run_message_batch(
        _requests("a"),
        ledger_path=tmp_path / "l.jsonl",
        on_results=sink,
        api=FakeBatchServer(lambda _entry: succeeded(text)).api(),
        sleep=lambda _s: None,
    )
    assert sink.by_key["a"].text == text
