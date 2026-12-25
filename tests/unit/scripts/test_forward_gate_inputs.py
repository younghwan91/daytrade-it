"""forward_gate.py inputs: explicit ledger dirs, live wins a shared date, bad lines skipped.

#20: the gate globbed data/auto_trader*/ and data/news_judgments*/, so a date in both the
live and the paper ledger counted twice and backup dirs were merged in. #19: one malformed
line aborted the report. Rule: docs/research/frozen/2026-10-13-no-chase-regular-close-amend2.json.
"""

import datetime as dt
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "eval"))

from forward_gate import (  # noqa: E402
    DB_CONNECT_TIMEOUT_S,
    LEDGER_CHOICES,
    LEDGER_DIRS,
    OFFICIAL_LEDGERS,
    OUT,
    REGULAR_OUT,
    collect_trades,
    collect_uncounted,
    output_dirs,
    random_control,
    select_ledgers,
    withhold_on_missing_trades,
    withhold_on_unreadable,
    write_report,
)

from daytrade_it.infrastructure.external.anthropic_client import SIGNAL_THRESHOLD

D1, D2, D3 = dt.date(2026, 10, 13), dt.date(2026, 10, 14), dt.date(2026, 10, 15)


def _row(day: dt.date, hms: str, event: str, **kw: str) -> dict:
    return {"ts": f"{day.isoformat()}T{hms}+09:00", "event": event, **kw}


def _trade_rows(day: dt.date, exit_limit: str = "1010") -> list[dict]:
    t = "005930"
    return [
        _row(day, "09:00:01", "entry_submitted", ticker=t, order_id="P000001", limit="1000"),
        _row(day, "09:05:00", "entry_resolved", ticker=t, order_id="P000001", reason="filled"),
        _row(day, "15:00:00", "exit_submitted", ticker=t, order_id="P000002", limit=exit_limit),
    ]


def _write(path: Path, rows: list[dict], *, bad_after: int | None = None) -> None:
    lines = [json.dumps(r) + "\n" for r in rows]
    if bad_after is not None:
        lines.insert(bad_after, '{"ts": "2026-10-13T09:06:00+09:00", "event": "fi\n')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(lines), encoding="utf-8")


def _ledger(data: Path, dirname: str, day: dt.date, exit_limit: str = "1010") -> None:
    _write(data / dirname / f"{day.isoformat()}.jsonl", _trade_rows(day, exit_limit))


class FakeBars:
    """No minute bars: the exit falls back to the exit limit; control prices per ticker."""

    def __init__(self, closes: dict[str, float] | None = None) -> None:
        self.closes = closes or {}

    def close_at_or_after(self, code: str, ts: dt.datetime, fallback: float) -> float:
        return fallback

    def open_after(self, code: str, ts: dt.datetime) -> float:
        return 1000.0

    def close_by(self, code: str, day: dt.date) -> float:
        return self.closes[code]


def _kinds(files: list) -> list[tuple[dt.date, str]]:
    return [(f.day, f.kind) for f in files]


def test_ledger_kinds_are_the_four_explicit_dirs_live_first() -> None:
    assert LEDGER_DIRS == {
        "live": ("auto_trader", "news_judgments"),
        "paper": ("auto_trader_paper", "news_judgments_paper"),
    }
    assert LEDGER_CHOICES == {"both": ("live", "paper"), "live": ("live",), "paper": ("paper",)}
    assert DB_CONNECT_TIMEOUT_S == 5


def test_selection_picks_only_the_requested_kind_and_ignores_unknown_dirs(
    tmp_path: Path,
) -> None:
    _ledger(tmp_path, "auto_trader", D1)
    _ledger(tmp_path, "auto_trader_paper", D2)
    _ledger(tmp_path, "auto_trader_paper", D3)
    _ledger(tmp_path, "auto_trader_backup", D1)  # a copy: never read
    _ledger(tmp_path, "auto_trader_exp", D2)
    (tmp_path / "auto_trader_paper" / "notes.jsonl").write_text("not a ledger\n", encoding="utf-8")
    (tmp_path / "auto_trader_paper" / "poller.lock").write_text("", encoding="utf-8")

    files, overlap = select_ledgers(tmp_path, LEDGER_CHOICES["paper"], D1)
    assert _kinds(files) == [(D2, "paper"), (D3, "paper")]
    files, overlap = select_ledgers(tmp_path, LEDGER_CHOICES["live"], D1)
    assert _kinds(files) == [(D1, "live")]
    files, overlap = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D1)
    assert _kinds(files) == [(D1, "live"), (D2, "paper"), (D3, "paper")]
    assert overlap == []
    files, _ = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D3)
    assert _kinds(files) == [(D3, "paper")]

    unreadable: dict[str, list[int]] = {}
    files, _ = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D1)
    trades = collect_trades(FakeBars(), files, tmp_path, unreadable)
    assert [t.day for t in trades] == [D1, D2, D3]  # the backup copies add nothing
    assert unreadable == {}


def test_same_date_in_both_ledgers_counts_once_from_live(tmp_path: Path) -> None:
    _ledger(tmp_path, "auto_trader", D1, exit_limit="1020")
    _ledger(tmp_path, "auto_trader_paper", D1, exit_limit="990")
    _ledger(tmp_path, "auto_trader_paper", D2)

    files, overlap = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D1)
    assert _kinds(files) == [(D1, "live"), (D2, "paper")]
    assert overlap == [D1]
    trades = collect_trades(FakeBars(), files, tmp_path, {})
    assert [(t.day, t.exit) for t in trades] == [(D1, 1020.0), (D2, 1010.0)]

    files, overlap = select_ledgers(tmp_path, LEDGER_CHOICES["paper"], D1)
    assert _kinds(files) == [(D1, "paper"), (D2, "paper")]
    assert overlap == []


def test_malformed_ledger_line_is_skipped_and_reported(tmp_path: Path) -> None:
    path = tmp_path / "auto_trader_paper" / f"{D1.isoformat()}.jsonl"
    _write(path, _trade_rows(D1), bad_after=2)  # line 3 is cut mid-write
    files, _ = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D1)
    unreadable: dict[str, list[int]] = {}
    trades = collect_trades(FakeBars(), files, tmp_path, unreadable)
    assert [(t.day, t.entry, t.exit) for t in trades] == [(D1, 1000.0, 1010.0)]
    assert unreadable == {f"auto_trader_paper/{D1.isoformat()}.jsonl": [3]}


def test_control_reads_only_the_judgments_of_the_days_ledger_kind(tmp_path: Path) -> None:
    def judged(ticker: str) -> dict:
        return {
            "key": f"a|{ticker}",
            "ticker": ticker,
            "judged_at": f"{D1.isoformat()}T09:10:00+09:00",
            "v2": {"score": SIGNAL_THRESHOLD + 0.5},
        }

    _write(tmp_path / "news_judgments" / f"{D1.isoformat()}.jsonl", [judged("LIVE01")])
    _write(
        tmp_path / "news_judgments_paper" / f"{D1.isoformat()}.jsonl",
        [judged("PAPER1")],
        bad_after=1,
    )
    bars = FakeBars({"LIVE01": 1100.0, "PAPER1": 1010.0})
    unreadable: dict[str, list[int]] = {}
    control = random_control(bars, {D1: "paper"}, random.Random(0), tmp_path, unreadable)
    assert round(control[D1], 1) == round(100 - 36.7, 1)  # PAPER1 only, not LIVE01 (+1000bp)
    assert unreadable == {f"news_judgments_paper/{D1.isoformat()}.jsonl": [2]}


def test_unreadable_input_withholds_promote_and_keeps_the_gate_result() -> None:
    clean = {"promote": True}
    withhold_on_unreadable(clean, {})
    assert clean == {"promote": True, "promote_gates": True, "unreadable_lines": {}}

    damaged = {"promote": True}
    withhold_on_unreadable(damaged, {"auto_trader_paper/2026-10-13.jsonl": [3, 7]})
    assert damaged["promote"] is False
    assert damaged["promote_gates"] is True
    assert damaged["promote_withheld"] == "2 unreadable input line(s) in 1 file(s)"


def test_report_names_the_inputs_overlap_and_unreadable_lines(tmp_path: Path) -> None:
    rep = {
        "generated_at": "2026-10-15T15:50:00",
        "since": "2026-10-13",
        "days": ["2026-10-13"],
        "n_trades": 1,
        "median_bp": 63.3,
        "promote": True,
        "gates": {"G7_sample": {"value": 1, "ok": False}},
        "per_day_sum_bp": {"2026-10-13": 63.3},
        "ledgers": "both",
        "ledger_overlap_days": ["2026-10-13"],
    }
    withhold_on_unreadable(rep, {"auto_trader/2026-10-13.jsonl": [2]})
    md = write_report(rep, tmp_path / "out")
    assert "promote=False" in md.splitlines()[0]
    assert "ledgers: both" in md
    assert "same date in both ledgers (live used, paper dropped): 2026-10-13" in md
    assert "auto_trader/2026-10-13.jsonl lines [2]" in md
    saved = json.loads((tmp_path / "out" / "latest.json").read_text(encoding="utf-8"))
    assert saved["unreadable_lines"] == {"auto_trader/2026-10-13.jsonl": [2]}


def test_only_the_both_run_writes_the_official_reports(tmp_path: Path) -> None:
    """amend3: a live- or paper-only subset must never land in the resume-condition file."""
    assert OFFICIAL_LEDGERS == "both"
    assert output_dirs("both") == (OUT, REGULAR_OUT)
    out, regular_out = tmp_path / "forward_gate", tmp_path / "forward_gate" / "regular_close"
    for kind in ("live", "paper"):
        assert output_dirs(kind, out, regular_out) == (out / kind, regular_out / kind)

    rep = {
        "generated_at": "2026-10-15T15:50:00",
        "since": "2026-10-13",
        "days": ["2026-10-13"],
        "n_trades": 1,
        "median_bp": 63.3,
        "promote": True,
        "gates": {"G7_sample": {"value": 1, "ok": False}},
        "per_day_sum_bp": {"2026-10-13": 63.3},
        "ledgers": "paper",
        "ledger_overlap_days": [],
    }
    withhold_on_unreadable(rep, {})
    for d in output_dirs("paper", out, regular_out):
        write_report(rep, d)
    assert not (out / "latest.json").exists()
    assert not (regular_out / "latest.json").exists()
    assert (out / "paper" / "latest.json").exists()
    assert (regular_out / "paper" / "latest.json").exists()


def test_entry_without_an_exit_order_withholds_promote_except_on_holidays(tmp_path: Path) -> None:
    _ledger(tmp_path, "auto_trader_paper", D1)
    for day in (D2, D3):
        _write(
            tmp_path / "auto_trader_paper" / f"{day.isoformat()}.jsonl",
            _trade_rows(day)[:2],  # bought, no exit_submitted
        )
    files, _ = select_ledgers(tmp_path, LEDGER_CHOICES["both"], D1)
    uncounted = collect_uncounted(files, holidays=[D3])
    assert uncounted == {D2.isoformat(): ["005930"]}

    clean = {"promote": True}
    withhold_on_missing_trades(clean, {}, [])
    assert clean["promote"] is True
    assert "promote_withheld" not in clean

    rep = {"promote": True}
    withhold_on_unreadable(rep, {"auto_trader_paper/x.jsonl": [1]})
    withhold_on_missing_trades(rep, uncounted, [D1])
    assert rep["promote"] is False
    assert rep["promote_gates"] is True
    assert rep["promote_withheld"].split("; ") == [
        "1 unreadable input line(s) in 1 file(s)",
        "1 entry(ies) not counted as trades on 1 day(s)",
        "1 session(s) dropped for missing minute bars",
    ]
