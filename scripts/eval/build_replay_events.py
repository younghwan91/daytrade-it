"""Build replay events per trading day (spec 2026-09-15, data option B).

    uv run python scripts/eval/build_replay_events.py --kr-quant-days 2026-09-07,2026-09-08,2026-09-09,2026-09-10,2026-09-11

- Days with a daemon archive (`data/news_judgments/DAY.jsonl`): archive only.
  Poll times come from `data/news_signal_daemon.log` ("Toss news poll complete").
- `--kr-quant-days`: kr_quant `news_articles` pairs, keyed like the daemon
  (uuid5(TOSS_NEWS_NAMESPACE, id)), judged with the live v2 prompt and parser
  (cached in `data/eval/cache/replay_v2.jsonl`) in one Message Batch (`anthropic_batch`;
  ledger `replay_v2.batches.jsonl` lets a rerun resume a running batch, and no event
  file is written while one runs), timed with the archive's
  median detect delay on the daemon's poll grid. A day that already has an
  archive file is never overwritten by kr_quant-sourced events -- it is
  skipped with a warning (archive is the ground truth for that day).
- `--check-days`: judge kr_quant pairs for these days into the cache ONLY
  (no event files written) -- used for the reproducibility check against
  archive judgments (see task-5-brief.md Step 3).
- `--features v2|v4` (default v2): v4 builds events from each archive row's
  `v4_shadow` judgment instead of `v2`, into `data/eval/replay_events_v4/`.
  Rows without a `v4_shadow` are excluded (count printed). kr_quant days have
  no v4 judgment and are skipped entirely in v4 mode (task-8: stage-1 prompt
  comparison, v2 vs v4, zero extra LLM cost).
- `--archive-dir` / `--daemon-log` / `--out-dir`: build from another judgment archive,
  e.g. the paper daemon's `data/news_judgments_paper/` (issue #25), into another event
  directory -- stored judgments only, no LLM call.
Run on trader, then copy `data/eval/replay_events/` (or `_v4/`) to simnode.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
from dataclasses import asdict
from pathlib import Path
from uuid import uuid5

import psycopg2

from daytrade_it.application.replay.events import (
    ReplayEvent,
    dump_events,
    events_from_archive,
    median_detect_delay,
    schedule_detected,
)
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.infrastructure.brokers.base import KST
from daytrade_it.infrastructure.external.anthropic_batch import (
    BatchItemResult,
    BatchRequest,
    MessageBatchesAPI,
    run_message_batch,
)
from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    SchemaError,
    build_prompt,
    parse_features,
)
from daytrade_it.infrastructure.external.quant_airflow_db_client import QuantAirflowDBClient
from daytrade_it.infrastructure.external.toss_news_client import TOSS_NEWS_NAMESPACE
from daytrade_it.shared.config import get_settings

ARCHIVE = Path("data/news_judgments")
DAEMON_LOG = Path("data/news_signal_daemon.log")
OUT = Path("data/eval/replay_events")
OUT_V4 = Path("data/eval/replay_events_v4")
CACHE = Path("data/eval/cache/replay_v2.jsonl")
#: Message Batches ledger for CACHE (batch id + custom_id -> key), so reruns resume.
LEDGER = Path("data/eval/cache/replay_v2.batches.jsonl")


def to_v4_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Archive rows with `v2` swapped for `v4_shadow` (task-8: stage-1 prompt comparison).

    A pair the shadow judge never scored (`v4_shadow` missing/None) has no
    features to build a v4 event from and is excluded; the caller reports how
    many. `events_from_archive` only reads the `v2` key, so building v4 event
    files needs no change there -- just feeding it rows where `v2` already
    holds the v4_shadow judgment.
    """
    kept = []
    excluded = 0
    for r in rows:
        if not r.get("v4_shadow"):
            excluded += 1
            continue
        kept.append({**r, "v2": r["v4_shadow"]})
    return kept, excluded


def parse_poll_line(line: str) -> dt.datetime | None:
    """Parse one daemon-log line into a poll timestamp (KST), or None.

    Only "Toss news poll complete" lines count as polls; other JSON lines and
    non-JSON lines (both occur in the log) are skipped.
    """
    if "Toss news poll complete" not in line:
        return None
    try:
        ts = dt.datetime.fromisoformat(json.loads(line)["timestamp"].replace("Z", "+00:00"))
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
    return ts.astimezone(KST)


def poll_times(day: dt.date, log_path: Path = DAEMON_LOG) -> list[dt.datetime]:
    out = []
    for line in log_path.open(encoding="utf-8"):
        ts = parse_poll_line(line)
        if ts is not None and ts.date() == day:
            out.append(ts)
    return out


def judge_gap(rows: list[dict]) -> dt.timedelta:
    ts = sorted(dt.datetime.fromisoformat(r["judged_at"]) for r in rows)
    gaps = [
        (b - a).total_seconds()
        for a, b in zip(ts, ts[1:], strict=False)
        if 0 < (b - a).total_seconds() < 60
    ]
    return dt.timedelta(seconds=statistics.median(gaps))


def kr_quant_pairs(day: dt.date, prev_close_day: dt.date) -> list[dict]:
    """Pairs the daemon's filters would keep: published after the prior close, before 15:20."""
    with psycopg2.connect(os.environ["KR_QUANT_DB"], connect_timeout=5) as c, c.cursor() as cur:
        cur.execute(
            """SELECT a.id, t.ticker, a.title, a.summary, a.content, a.category, a.published_at
               FROM news_articles a JOIN news_article_tickers t ON t.article_id = a.id
               WHERE a.source = 'toss' AND a.published_at >= %s AND a.published_at < %s""",
            (
                dt.datetime.combine(prev_close_day, dt.time(15, 20), tzinfo=KST),
                dt.datetime.combine(day, dt.time(15, 20), tzinfo=KST),
            ),
        )
        cols = ["id", "ticker", "title", "summary", "content", "category", "published_at"]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


def prior_close_day(db: QuantAirflowDBClient, day: dt.date) -> dt.date:
    bars = db.get_adjusted_daily_bars(
        Ticker(value="005930"),
        start=day - dt.timedelta(days=14),
        end=day - dt.timedelta(days=1),
    )
    return bars[-1].date


def judge(
    pairs: list[dict], stocks: dict, *, api: MessageBatchesAPI | None = None
) -> tuple[dict[str, dict], int]:
    """Judge uncached pairs in one Message Batch with the live v2 prompt and parser.

    Each request is `build_prompt` + `request_payload` -- the body `score_article` sends --
    and each answer goes through the live `parse_features`, so cache rows are identical to
    the synchronous path's. Batch ids go to `LEDGER` so a rerun resumes a running batch.
    A pair whose item fails (API error) or whose answer violates the schema is skipped
    with a warning and left uncached; the next run sends it again.

    Returns:
        (cache: key -> v2 judgment, items still in a running batch -- 0 when all collected)
    """
    cache: dict[str, dict] = {}
    if CACHE.exists():
        cache = {
            json.loads(line)["key"]: json.loads(line)["v2"] for line in CACHE.open(encoding="utf-8")
        }
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    requests: list[BatchRequest] = []
    for p in pairs:
        key = f"{p['live_id']}|{p['ticker']}"
        if key in cache:
            continue
        s = stocks[p["ticker"]]
        system, user = build_prompt(
            code=p["ticker"],
            name=s.name,
            market=s.market,
            sector=s.sector,
            title=p["title"],
            body=p["summary"] or p["content"],
            category=p["category"],
        )
        requests.append(BatchRequest(key=key, system=system, user=user))

    def store(results: list[BatchItemResult]) -> None:
        with CACHE.open("a", encoding="utf-8") as out:
            for res in results:
                if res.key in cache:
                    continue
                if res.text is None:
                    print(f"WARNING: batch item {res.status} for {res.key}: {res.error} -- skip")
                    continue
                try:
                    f = parse_features(res.text)
                except SchemaError as exc:
                    # A single pair's model output can fail the fixed schema (e.g. a
                    # persistence value outside the allowed set) -- skip that pair rather
                    # than losing every already-judged pair in the run.
                    print(f"WARNING: schema violation for {res.key}: {exc} -- skipping this pair")
                    continue
                cache[res.key] = {**asdict(f), "score": f.score()}
                row = {"key": res.key, "v2": cache[res.key]}
                out.write(json.dumps(row, ensure_ascii=False) + "\n")

    summary = run_message_batch(
        requests, ledger_path=LEDGER, on_results=store, model=DEFAULT_MODEL, api=api
    )
    return cache, summary.in_flight


def load_kr_quant_pairs(db: QuantAirflowDBClient, day: dt.date, stocks: dict) -> list[dict]:
    prior = prior_close_day(db, day)
    pairs = [p for p in kr_quant_pairs(day, prior) if p["ticker"] in stocks]
    for p in pairs:
        p["live_id"] = str(uuid5(TOSS_NEWS_NAMESPACE, p["id"]))
    return pairs


def build_kr_quant_events(
    pairs: list[dict],
    judged: dict[str, dict],
    stocks: dict,
    day: dt.date,
    delay: dt.timedelta,
    poll_every: dt.timedelta,
    gap: dt.timedelta,
) -> list[ReplayEvent]:
    sched = schedule_detected(
        [(p["live_id"], p["ticker"], p["published_at"].astimezone(KST)) for p in pairs],
        day,
        delay,
        poll_every,
        gap,
    )
    events = []
    seen: set[str] = set()
    for p in sorted(pairs, key=lambda x: x["published_at"]):
        key = f"{p['live_id']}|{p['ticker']}"
        if key in seen:
            continue
        seen.add(key)
        if key not in judged:
            # the batch item failed or its answer failed schema validation (see judge()) --
            # no features to build an event from.
            continue
        decide, batch = sched[(p["live_id"], p["ticker"])]
        s = stocks[p["ticker"]]
        events.append(
            ReplayEvent(
                key=key,
                article_id=p["live_id"],
                ticker=p["ticker"],
                name=s.name,
                market=s.market,
                sector=s.sector,
                title=p["title"],
                category=p["category"],
                published_at=p["published_at"].astimezone(KST),
                decide_at=decide,
                batch_at=batch,
                features=judged[key],
                source="kr_quant",
            )
        )
    return events


def build_archive_events(
    archive_dir: Path,
    out_dir: Path,
    log_path: Path,
    stocks: dict,
    *,
    features: str = "v2",
) -> tuple[list[dt.date], list[dict]]:
    """Write one event file per archive day in `archive_dir` from its stored judgments.

    No LLM call: each event carries the judgment the daemon recorded (`v2`, or `v4_shadow`
    with `features="v4"`). Poll times come from `log_path`.

    Returns:
        (archive days, every archive row read -- for the kr_quant detect-delay fit)
    """
    archive_days = sorted(dt.date.fromisoformat(p.stem) for p in archive_dir.glob("*.jsonl"))
    all_rows: list[dict] = []
    for day in archive_days:
        path = archive_dir / f"{day}.jsonl"
        rows = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
        all_rows += rows
        day_rows = rows
        if features == "v4":
            day_rows, excluded = to_v4_rows(rows)
            if excluded:
                print(f"{day}: excluded {excluded} pair(s) without a v4_shadow judgment")
        events = events_from_archive(day_rows, poll_times(day, log_path), stocks)
        dump_events(out_dir / f"{day}.jsonl", events)
        print(day, "archive events", len(events))
    return archive_days, all_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kr-quant-days", default="")
    ap.add_argument(
        "--check-days",
        default="",
        help="Judge kr_quant pairs for these days into the cache only -- no event files written "
        "(reproducibility check against archive judgments; R4).",
    )
    ap.add_argument(
        "--features",
        choices=["v2", "v4"],
        default="v2",
        help="v4 builds events from each archive row's v4_shadow judgment instead of v2, "
        "written to data/eval/replay_events_v4/. Rows without a v4_shadow are excluded "
        "(count printed). kr_quant days have no v4 judgment and are skipped in v4 mode.",
    )
    ap.add_argument(
        "--archive-dir",
        type=Path,
        default=ARCHIVE,
        help=f"judgment archive to build archive-day events from (default {ARCHIVE}; the paper "
        "daemon writes data/news_judgments_paper/, issue #25). No LLM call: events reuse the "
        "stored judgments.",
    )
    ap.add_argument(
        "--daemon-log",
        type=Path,
        default=DAEMON_LOG,
        help=f"daemon JSON log with the poll times (default {DAEMON_LOG})",
    )
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help=f"event directory (default {OUT}, {OUT_V4} with --features v4)",
    )
    args = ap.parse_args()
    out_dir = args.out_dir or (OUT_V4 if args.features == "v4" else OUT)
    stocks = QuantAirflowDBClient().get_stock_master()
    archive_days, all_rows = build_archive_events(
        args.archive_dir, out_dir, args.daemon_log, stocks, features=args.features
    )

    if args.features == "v4":
        # No shadow judgment exists for kr_quant days (v4_shadow is only recorded by the
        # live daemon's archive rows) -- skip check-days/kr-quant-days entirely.
        if args.check_days or args.kr_quant_days:
            print("--features v4: skipping --check-days/--kr-quant-days (no v4 judgment source)")
        return

    delay, gap = median_detect_delay(all_rows), judge_gap(all_rows)
    poll_every = dt.timedelta(seconds=get_settings().krx_news.toss_poll_interval_seconds)
    db = QuantAirflowDBClient()

    check_days = [dt.date.fromisoformat(d) for d in args.check_days.split(",") if d]
    check_pairs = {day: load_kr_quant_pairs(db, day, stocks) for day in check_days}

    kq_days = [dt.date.fromisoformat(d) for d in args.kr_quant_days.split(",") if d]
    kq_pairs: dict[dt.date, list[dict]] = {}
    for day in kq_days:
        if day in archive_days:
            print(
                f"WARNING: {day} has an archive file -- skipping kr_quant events "
                "(archive days use the archive only, per data option B)"
            )
            continue
        kq_pairs[day] = load_kr_quant_pairs(db, day, stocks)

    # Every uncached pair of every requested day goes out in ONE batch.
    all_pairs = [p for pairs in (*check_pairs.values(), *kq_pairs.values()) for p in pairs]
    judged, in_flight = judge(all_pairs, stocks) if all_pairs else ({}, 0)
    if in_flight:
        print(
            f"{in_flight} pair(s) still in a running batch ({LEDGER}) -- no kr_quant event "
            "file written; rerun the same command to collect them"
        )
        return

    for day, pairs in check_pairs.items():
        print(day, "check-days judged", len(pairs), "pairs into cache (no event file written)")

    for day, pairs in kq_pairs.items():
        events = build_kr_quant_events(pairs, judged, stocks, day, delay, poll_every, gap)
        dump_events(out_dir / f"{day}.jsonl", events)
        print(day, "kr_quant events", len(events))

    # kr_quant_days for meta.json is derived from what's actually on disk, not just this
    # invocation's --kr-quant-days -- so a --check-days-only run (no --kr-quant-days) never
    # clobbers the kr_quant_days recorded by an earlier run.
    existing_kq_days = sorted(
        d
        for p in out_dir.glob("*.jsonl")
        if (d := dt.date.fromisoformat(p.stem)) not in archive_days
    )
    (out_dir / "meta.json").write_text(
        json.dumps(
            {
                "median_delay_s": delay.total_seconds(),
                "judge_gap_s": gap.total_seconds(),
                "poll_every_s": poll_every.total_seconds(),
                "archive_days": [str(d) for d in archive_days],
                "kr_quant_days": [str(d) for d in existing_kq_days],
            },
            indent=1,
        ),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
