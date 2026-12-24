"""forward_gate.py `Bars.prefetch`: one minute_bars query per date, same gate output (#26).

The gate used to query minute_bars once per (code, date). `prefetch` reads a date's codes
with `code = any(%s)`; the cached rows -- and so the report -- must equal the per-pair path,
including codes with no bars (exit-limit fallback, control skip) and holiday days.
"""

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "eval"))

from forward_gate import Bars, LedgerFile, bar_keys, gate_since  # noqa: E402

from daytrade_it.infrastructure.external.anthropic_client import SIGNAL_THRESHOLD

D1, D2, D3 = dt.date(2026, 10, 13), dt.date(2026, 10, 14), dt.date(2026, 10, 15)


def _bar(code: str, day: dt.date, hhmm: str, open_: int, close: int) -> tuple:
    h, m = map(int, hhmm.split(":"))
    return (code, dt.datetime.combine(day, dt.time(h, m)), open_, close)


#: tz-naive KST rows, deliberately out of order. NOBARS has none; D3 has none at all
#: (a holiday the gate drops). Rows outside the day must stay out.
TABLE = [
    _bar("000660", D1, "15:00", 2000, 2030),
    _bar("005930", D1, "15:01", 1012, 1013),
    _bar("005930", D1, "09:10", 1000, 1005),
    _bar("005930", D1, "15:00", 1010, 1011),
    _bar("000660", D1, "09:11", 1990, 1995),
    _bar("005930", D2, "09:10", 1100, 1104),
    _bar("005930", D2, "15:00", 1120, 1121),
    _bar("000660", D2, "09:11", 2100, 2090),
    _bar("000660", D2, "15:00", 2080, 2070),
    _bar("005930", D3 + dt.timedelta(days=1), "00:00", 1, 1),  # first instant after D3
    _bar("005930", D1 - dt.timedelta(days=1), "23:59", 1, 1),
]


class FakeCursor:
    """Answers the two minute_bars queries `Bars` sends, from `TABLE`, and the daily_bars check."""

    def __init__(self, table: list[tuple], code_text=lambda c: c, daily=()) -> None:
        self.table = table
        self.daily = set(daily)  # dates with a daily_bars row
        self.code_text = code_text  # how the DB spells a code back (e.g. padded)
        self.executes: list[tuple[str, tuple]] = []
        self._rows: list[tuple] = []

    def execute(self, sql: str, params: tuple) -> None:
        self.executes.append((sql, params))
        assert "at time zone" not in sql.lower()
        if "daily_bars" in sql:
            self._rows = [(int(params[1] in self.daily),)]
        elif "any(%s)" in sql:
            codes, lo, hi = params
            rows = [r for r in self._in_day(lo, hi) if r[0] in codes]
            rows.sort(key=lambda r: (r[0], r[1]))
            self._rows = [(self.code_text(r[0]), r[1], r[2], r[3]) for r in rows]
        else:
            code, lo, hi = params
            rows = sorted((r for r in self._in_day(lo, hi) if r[0] == code), key=lambda r: r[1])
            self._rows = [(r[1], r[2], r[3]) for r in rows]

    def _in_day(self, lo: dt.date, hi: dt.date) -> list[tuple]:
        lo_ts, hi_ts = dt.datetime.combine(lo, dt.time()), dt.datetime.combine(hi, dt.time())
        return [r for r in self.table if lo_ts <= r[1] < hi_ts]

    def fetchall(self) -> list[tuple]:
        return self._rows


class PerPairBars(Bars):
    """The pre-#26 path: no prefetch, one query per (code, date)."""

    def prefetch(self, day: dt.date, codes) -> None:
        return None


CODES = ("005930", "000660", "NOBARS")


def test_prefetch_caches_exactly_what_the_per_pair_query_returns() -> None:
    per_pair, batched = PerPairBars(FakeCursor(TABLE)), Bars(FakeCursor(TABLE))
    for day in (D1, D2, D3):
        batched.prefetch(day, CODES)
    assert len(batched.cur.executes) == 3  # one per date
    for day in (D1, D2, D3):
        for code in CODES:
            assert batched.day(code, day) == per_pair.day(code, day), (code, day)
    assert len(batched.cur.executes) == 3  # every lookup served from the cache
    assert batched.day("NOBARS", D1) == []
    assert [r[0].time() for r in batched.day("005930", D1)] == [
        dt.time(9, 10),
        dt.time(15, 0),
        dt.time(15, 1),
    ]
    batched.prefetch(D1, CODES)  # all cached: no query
    assert len(batched.cur.executes) == 3


def test_prefetch_falls_back_to_per_pair_when_the_db_spells_codes_differently() -> None:
    cur = FakeCursor(TABLE, code_text=lambda c: c + "  ")  # e.g. a padded char(n) column
    bars = Bars(cur)
    bars.prefetch(D1, CODES)
    assert bars.cache == {}  # nothing cached from a batch it cannot match
    assert bars.day("005930", D1) == PerPairBars(FakeCursor(TABLE)).day("005930", D1)


def test_prefetch_leaves_codes_with_null_bars_to_the_per_pair_path() -> None:
    """A NULL open/close must not stop the gate on a key the old path never read."""
    table = [*TABLE, ("NULLBAR", dt.datetime.combine(D1, dt.time(9, 30)), None, 100)]
    bars = Bars(FakeCursor(table))
    bars.prefetch(D1, (*CODES, "NULLBAR"))
    assert ("NULLBAR", D1) not in bars.cache
    assert bars.day("005930", D1) == PerPairBars(FakeCursor(TABLE)).day("005930", D1)


def _row(day: dt.date, hms: str, event: str, **kw: str) -> dict:
    return {"ts": f"{day.isoformat()}T{hms}+09:00", "event": event, **kw}


def _trade(day: dt.date, ticker: str, n: int, limit: str) -> list[dict]:
    entry, exit_ = f"P{n:06d}", f"P{n + 1:06d}"
    return [
        _row(day, "09:00:01", "entry_submitted", ticker=ticker, order_id=entry, limit=limit),
        _row(day, "09:05:00", "entry_resolved", ticker=ticker, order_id=entry, reason="filled"),
        _row(day, "15:00:00", "exit_submitted", ticker=ticker, order_id=exit_, limit=limit),
    ]


def _judged(day: dt.date, ticker: str, hhmm: str = "09:10") -> dict:
    return {
        "key": f"a|{ticker}",
        "ticker": ticker,
        "judged_at": f"{day.isoformat()}T{hhmm}:00+09:00",
        "v2": {"score": SIGNAL_THRESHOLD + 0.5},
    }


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _fixture(data: Path) -> None:
    for day in (D1, D2):
        trades = _trade(day, "005930", 1, "1000") + _trade(day, "000660", 3, "2000")
        trades += _trade(day, "NOBARS", 5, "500")  # exit price falls back to the limit
        _write(data / "auto_trader_paper" / f"{day.isoformat()}.jsonl", trades)
        _write(
            data / "news_judgments_paper" / f"{day.isoformat()}.jsonl",
            [
                _judged(day, "005930"),
                _judged(day, "000660", "09:00"),
                _judged(day, "NOBARS"),  # no open: skipped from the control pool
                _judged(day, "005930", "14:45"),  # after 14:30: not a candidate
            ],
        )
    # D3: trades on a code with no bars that day -> the gate drops D3 as a holiday.
    _write(data / "auto_trader_paper" / f"{D3.isoformat()}.jsonl", _trade(D3, "005930", 1, "1"))
    _write(data / "news_judgments_paper" / f"{D3.isoformat()}.jsonl", [_judged(D3, "000660")])


def _report(bars: Bars, data: Path) -> str:
    rep = gate_since(bars, D1, n_trials=200, seed=0, ledgers="both", data_dir=data)
    rep.pop("generated_at")
    return json.dumps(rep, sort_keys=True, default=str)


def test_gate_report_is_unchanged_and_queries_scale_with_dates(tmp_path: Path) -> None:
    _fixture(tmp_path)
    per_pair, batched = PerPairBars(FakeCursor(TABLE)), Bars(FakeCursor(TABLE))
    expected = _report(per_pair, tmp_path)
    assert _report(batched, tmp_path) == expected
    assert len(batched.cur.executes) == 4  # D1, D2, D3: one query each, + was D3 a session
    assert len(per_pair.cur.executes) > 3  # the old path: one per (code, date)
    rep = json.loads(expected)
    assert rep["dropped_no_market_days"] == [D3.isoformat()]
    assert rep["missing_bar_days"] == []
    assert rep["uncounted_entries"] == {}
    assert rep["n_trades"] == 6

    # The regular-close segment reuses the same Bars: everything is already cached.
    _report(batched, tmp_path)
    assert len(batched.cur.executes) == 4


def test_a_session_dropped_for_missing_bars_is_told_apart_from_a_holiday(tmp_path: Path) -> None:
    """The collector failed on D3: the market traded, so its trades are lost, not void."""
    _fixture(tmp_path)
    by_daily = json.loads(_report(Bars(FakeCursor(TABLE, daily=[D3])), tmp_path))
    assert by_daily["dropped_no_market_days"] == [D3.isoformat()]
    assert by_daily["missing_bar_days"] == [D3.isoformat()]
    assert by_daily["promote_withheld"] == "1 session(s) dropped for missing minute bars"

    bars = Bars(FakeCursor([*TABLE, _bar("005930", D3, "09:10", 1, 1)]))
    assert bars.is_session(D3)
    assert not Bars(FakeCursor(TABLE)).is_session(D3)


def test_bar_keys_skips_non_string_tickers(tmp_path: Path) -> None:
    """A null or int ticker in a hand-edited ledger must not reach `sorted`/`any(%s)`."""
    ledger = tmp_path / "auto_trader_paper" / f"{D1.isoformat()}.jsonl"
    rows = _trade(D1, "005930", 1, "1000")
    rows.append(_row(D1, "15:00:00", "exit_submitted", order_id="P000009", limit="1"))
    rows[-1]["ticker"] = None
    rows.append({**rows[-1], "ticker": 5930})
    _write(ledger, rows)
    _write(tmp_path / "news_judgments_paper" / f"{D1.isoformat()}.jsonl", [_judged(D1, "000660")])
    keys = bar_keys([LedgerFile(day=D1, kind="paper", path=ledger)], tmp_path)
    assert all(isinstance(c, str) for codes in keys.values() for c in codes)
    assert "005930" in keys[D1]
