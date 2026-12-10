"""replay_parity --paper: ledger/log paths and the paper_fill divergence class (#25)."""

import datetime as dt
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "eval"))

from replay_parity import (  # noqa: E402
    INTRA,
    KNOCK_ON,
    PAPER_FILL,
    VINTAGE,
    build_parser,
    divergences,
    ledger_paths,
    live_decisions,
    load_live_ledger,
    match_decisions,
    match_summary,
    passing_classes,
)

from daytrade_it.infrastructure.brokers.base import KST

PAPER_DAY = dt.date(2026, 11, 2)
PERSISTED = "news_signal_poller: ACTIONABLE SIGNAL PERSISTED"
CAP = "concurrent position cap reached"


def _at(hms: str) -> dt.datetime:
    h, m, s = map(int, hms.split(":"))
    return dt.datetime(2026, 11, 2, h, m, s, tzinfo=KST)


def _log(hms: str, event: str, **kw: object) -> dict:
    utc = _at(hms).astimezone(dt.UTC)
    return {"event": event, "timestamp": utc.isoformat().replace("+00:00", "Z"), **kw}


def _ledger(hms: str, event: str, **kw: object) -> dict:
    return {"ts": _at(hms).isoformat(), "event": event, "live": True, **kw}


def _fill(hms: str, t: str, order_id: str) -> dict:
    """The `fill` row AutoTrader writes when CorePaperBroker reports an entry filled."""
    return _ledger(hms, "fill", ticker=t, order_id=order_id, side="BUY", quantity=1, role="entry")


def _buy(hms: str, t: str, price: int) -> dict:
    return {
        "ts": _at(hms),
        "ticker": t,
        "side": "buy",
        "qty": 1,
        "price": Decimal(price),
        "order_id": f"S-{t}-{hms}",
        "limit": Decimal(price),
        "resting": False,
    }


#: The paper daemon's day. A's entry at the ask rested on paper and was TTL-cancelled
#: unfilled (no `fill` row); B, judged after that cancel freed the slot, was entered and
#: filled on paper.
PAPER_LEDGER_ROWS = [
    _ledger("08:59:00", "baseline", positions={}),
    _ledger("09:05:01", "entry_submitted", ticker="A", order_id="p1", limit="10000"),
    _ledger("09:10:01", "entry_cancelled", ticker="A", order_id="p1", reason="ttl", filled=0),
    _ledger("09:20:01", "entry_submitted", ticker="B", order_id="p2", limit="20000"),
    _fill("09:20:31", "B", "p2"),
    _ledger("15:00:00", "exit_submitted", ticker="B", order_id="p3", quantity=1, attempt=0),
]
PAPER_LOG_ROWS = [
    _log("09:05:00", "news_signal_poller: judged", ticker="A", title="a"),
    _log("09:05:00", PERSISTED, ticker="A"),
    _log("09:05:01", "auto_trader: ENTRY SUBMITTED", ticker="A", order_id="p1", limit="10000"),
    _log("09:20:00", "news_signal_poller: judged", ticker="B", title="b"),
    _log("09:20:00", PERSISTED, ticker="B"),
    _log("09:20:01", "auto_trader: ENTRY SUBMITTED", ticker="B", order_id="p2", limit="20000"),
]
#: The replay of that day (cap 1): A filled at once at the ask (SimBroker's marketable
#: rule) and was held to 15:00, so B was cap-skipped.
SIM_DECISIONS = [
    {"ticker": "A", "decide_at": _at("09:05:00"), "outcome": "entered"},
    {"ticker": "B", "decide_at": _at("09:20:00"), "outcome": "skipped", "reason": CAP},
]
SIM_LEDGER = [
    _ledger("09:05:00", "entry_submitted", ticker="A", order_id="S1", limit="10000"),
    _ledger("15:00:00", "exit_submitted", ticker="A", order_id="S2", quantity=1, attempt=0),
]
SIM_FILLS = [_buy("09:05:00", "A", 10000)]


def _paper_day(tmp_path: Path, *, paper: bool) -> list[dict]:
    path = tmp_path / f"{PAPER_DAY}.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in PAPER_LEDGER_ROWS), encoding="utf-8")
    ledger = load_live_ledger(PAPER_DAY, tmp_path)
    live = live_decisions(PAPER_LOG_ROWS, PAPER_DAY, set())
    pairs = match_decisions(SIM_DECISIONS, live, within=dt.timedelta(seconds=5))
    unused, counts = match_summary(pairs, live)
    assert [(s["ticker"], lv["outcome"]) for s, lv in pairs] == [("A", "entered"), ("B", "entered")]
    assert not unused and counts == {"live": 2, "replay": 2, "matched": 2, "union": 2}
    return divergences(
        pairs, ledger, SIM_LEDGER, SIM_FILLS, {}, {}, unmatched_live=unused, paper=paper
    )


def test_paper_ledger_fill_rule_differences_are_paper_fill(tmp_path: Path) -> None:
    rows = _paper_day(tmp_path, paper=True)
    assert [(r["kind"], r["ticker"], r["cls"]) for r in rows] == [
        ("decision", "B", PAPER_FILL),
        ("exit_qty", "A", PAPER_FILL),
        ("exit_qty", "B", PAPER_FILL),
    ]
    assert "holding A" in rows[0]["note"] and "09:10:01" in rows[0]["note"]
    assert "live 0, sim 1" in rows[1]["note"]
    assert all(r["cls"] in passing_classes(paper=True) for r in rows)


def test_same_ledgers_without_paper_keep_the_live_verdict(tmp_path: Path) -> None:
    """Default (live ledger) classification is untouched: no paper_fill, all other."""
    rows = _paper_day(tmp_path, paper=False)
    assert [(r["kind"], r["ticker"], r["cls"]) for r in rows] == [
        ("decision", "B", "other"),
        ("exit_qty", "A", "other"),
        ("exit_qty", "B", "other"),
    ]
    assert PAPER_FILL not in passing_classes(paper=False)
    assert passing_classes(paper=False) == {INTRA, VINTAGE, KNOCK_ON}


def _add_on_day() -> tuple[list[dict], list[dict], list[dict]]:
    """C: paper entry TTL-cancelled unfilled; the replay filled it and added on."""
    live = [
        _ledger("10:00:01", "entry_submitted", ticker="C", order_id="p1", limit="30000"),
        _ledger("10:05:01", "entry_cancelled", ticker="C", order_id="p1", reason="ttl", filled=0),
    ]
    sim = [
        _ledger("10:00:00", "entry_submitted", ticker="C", order_id="S1", limit="30000"),
        _ledger("10:30:00", "add_on_submitted", ticker="C", order_id="S2", limit="30300"),
        _ledger("15:00:00", "exit_submitted", ticker="C", order_id="S3", quantity=2, attempt=0),
    ]
    return live, sim, [_buy("10:00:00", "C", 30000), _buy("10:30:00", "C", 30300)]


def test_add_on_and_exit_after_a_one_sided_entry_fill_are_paper_fill() -> None:
    live, sim, fills = _add_on_day()
    rows = divergences([], live, sim, fills, {}, {}, paper=True)
    assert {(r["kind"], r["cls"]) for r in rows} == {
        ("add_on", PAPER_FILL),
        ("exit_qty", PAPER_FILL),
    }
    rows = divergences([], live, sim, fills, {}, {})
    assert {(r["kind"], r["cls"]) for r in rows} == {("add_on", "other"), ("exit_qty", "other")}


def test_paper_exit_gap_not_explained_by_fills_stays_other() -> None:
    """D filled on both sides; only the paper side never submitted its exit."""
    live = [
        _ledger("10:00:01", "entry_submitted", ticker="D", order_id="p1", limit="5000"),
        _fill("10:00:31", "D", "p1"),
    ]
    sim = [
        _ledger("10:00:00", "entry_submitted", ticker="D", order_id="S1", limit="5000"),
        _ledger("15:00:00", "exit_submitted", ticker="D", order_id="S2", quantity=1, attempt=0),
    ]
    rows = divergences([], live, sim, [_buy("10:00:00", "D", 5000)], {}, {}, paper=True)
    assert [(r["kind"], r["cls"]) for r in rows] == [("exit_qty", "other")]


def test_default_paths_are_the_live_ledger_and_the_0915_log() -> None:
    args = build_parser().parse_args(["--days", "2026-09-15"])
    assert not args.paper
    assert ledger_paths(args.paper, args.ledger_dir, args.live_log) == (
        Path("data/auto_trader"),
        Path("data/eval/news_signal_daemon_trader_0915.log"),
    )
    assert load_live_ledger.__defaults__ == (Path("data/auto_trader"),)


def test_paper_flag_switches_both_paths_and_explicit_paths_win() -> None:
    args = build_parser().parse_args(["--days", "2026-11-02", "--paper"])
    assert ledger_paths(args.paper, args.ledger_dir, args.live_log) == (
        Path("data/auto_trader_paper"),
        Path("data/news_signal_daemon.log"),
    )
    argv = ["--days", "2026-11-02", "--paper", "--ledger-dir", "L", "--live-log", "G"]
    args = build_parser().parse_args(argv)
    assert ledger_paths(args.paper, args.ledger_dir, args.live_log) == (Path("L"), Path("G"))


def test_events_dir_defaults_to_the_live_events_and_can_point_at_paper_events() -> None:
    assert build_parser().parse_args(["--days", "2026-10-29"]).events_dir == Path(
        "data/eval/replay_events"
    )
    argv = ["--days", "2026-10-29", "--events-dir", "E"]
    assert build_parser().parse_args(argv).events_dir == Path("E")
