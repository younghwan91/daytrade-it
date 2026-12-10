"""build_replay_events: poll-line parsing and archive-day event building."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "eval"))

import json  # noqa: E402

from build_replay_events import build_archive_events, parse_poll_line, to_v4_rows  # noqa: E402

from daytrade_it.application.replay.events import load_events
from daytrade_it.infrastructure.brokers.base import KST
from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo


def test_parse_poll_line_extracts_kst_timestamp_from_poll_complete_line() -> None:
    line = '{"event": "Toss news poll complete", "timestamp": "2026-09-14T00:00:35.123456Z"}'
    ts = parse_poll_line(line)
    assert ts is not None
    assert ts.tzinfo is not None
    assert ts.astimezone(KST).isoformat() == "2026-09-14T09:00:35.123456+09:00"


def test_parse_poll_line_ignores_non_poll_json_lines() -> None:
    line = '{"event": "Toss article judged", "timestamp": "2026-09-14T00:00:35Z"}'
    assert parse_poll_line(line) is None


def test_parse_poll_line_ignores_non_json_lines() -> None:
    assert parse_poll_line("not json at all\n") is None


def test_parse_poll_line_ignores_json_missing_timestamp() -> None:
    line = '{"event": "Toss news poll complete"}'
    assert parse_poll_line(line) is None


def test_to_v4_rows_excludes_pairs_without_a_v4_shadow_judgment() -> None:
    rows = [
        {"key": "a|005930", "v2": {"score": 0.5}, "v4_shadow": {"score": 0.8}},
        {"key": "b|000660", "v2": {"score": -0.2}, "v4_shadow": None},
    ]
    kept, excluded = to_v4_rows(rows)
    assert excluded == 1
    assert len(kept) == 1
    assert kept[0]["key"] == "a|005930"
    assert kept[0]["v2"] == {"score": 0.8}  # v4_shadow judgment substituted in as "v2"


def test_to_v4_rows_leaves_original_rows_unmodified() -> None:
    original = {"key": "a|005930", "v2": {"score": 0.5}, "v4_shadow": {"score": 0.8}}
    rows = [original]
    to_v4_rows(rows)
    assert original["v2"] == {"score": 0.5}


def _row(key: str, judged_at: str, score: float) -> dict:
    article, ticker = key.split("|")
    return {
        "key": key,
        "article_id": article,
        "ticker": ticker,
        "name": "n",
        "title": "t",
        "category": "breaking",
        "published_at": "2026-10-29T08:41:17+09:00",
        "judged_at": judged_at,
        "v2": {"score": score},
        "v4_shadow": None,
    }


def test_build_archive_events_reads_another_archive_and_log_without_llm(tmp_path: Path) -> None:
    """#25: paper days build from data/news_judgments_paper/ with the stored v2 judgments."""
    archive = tmp_path / "news_judgments_paper"
    archive.mkdir()
    rows = [
        _row("a|006800", "2026-10-29T09:00:33+09:00", 0.58),
        _row("b|066570", "2026-10-29T09:00:35+09:00", 0.53),
        _row("a|006800", "2026-10-29T09:05:00+09:00", 0.10),  # repeat key: first kept
    ]
    (archive / "2026-10-29.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows) + "\n", encoding="utf-8"
    )
    log = tmp_path / "daemon.log"
    log.write_text(
        "=== banner line\n"
        '{"event": "Toss news poll complete", "timestamp": "2026-10-29T00:00:30Z"}\n',
        encoding="utf-8",
    )
    out = tmp_path / "events"
    stocks = {c: StockInfo(code=c, name=c, market="KOSPI") for c in ("006800", "066570")}
    days, all_rows = build_archive_events(archive, out, log, stocks)
    assert [str(d) for d in days] == ["2026-10-29"]
    assert len(all_rows) == 3
    events = load_events(out / "2026-10-29.jsonl")
    assert [(e.key, e.features["score"]) for e in events] == [
        ("a|006800", 0.58),
        ("b|066570", 0.53),
    ]
    # both judgments fall in the 09:00:30 poll: batch_at = last judgment in it + 1 s
    assert {e.batch_at.isoformat() for e in events} == {"2026-10-29T09:00:36+09:00"}
