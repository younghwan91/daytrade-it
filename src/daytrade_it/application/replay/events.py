"""Replay input: one judged (article, ticker) pair with the time the daemon acted on it.

Live days come from the daemon's judgment archive (`data/news_judgments`):
`decide_at` is the real `judged_at`, and a poll's signals are entered right
after its last judgment (`batch_at`). Days before the daemon ran come from
kr_quant articles, detected at publish + the archive's median delay on the
daemon's poll grid. Features are the stored v2 judgment -- replay never
re-asks the model for a pair the daemon already judged.
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import statistics
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from uuid import UUID

from daytrade_it.domain.entities.news import NewsArticle
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.infrastructure.external.anthropic_client import ArticleFeatures
from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

FIRST_POLL = dt.time(9, 0, 30)
_FEATURE_FIELDS = {f.name for f in fields(ArticleFeatures)}


@dataclass(frozen=True)
class ReplayEvent:
    """One judged (article, ticker) pair and when the daemon decided and entered it.

    Attributes:
        key: Judgment-archive key of the pair.
        article_id: Article UUID as a string.
        ticker: Six-digit KRX code.
        name: Stock name.
        market: Market of the stock (e.g. KOSPI/KOSDAQ), None if unknown.
        sector: Sector of the stock, None if unknown.
        title: Article title.
        category: Article category, if any.
        published_at: Article publish time.
        decide_at: When the pair was judged (real or simulated).
        batch_at: When the poll's signals are entered (just after its last judgment).
        features: Stored v2 judgment fields (``ArticleFeatures`` keys plus extras).
        source: Origin of the event, e.g. ``"archive"`` for days from the judgment archive.
    """

    key: str
    article_id: str
    ticker: str
    name: str
    market: str | None
    sector: str | None
    title: str
    category: str | None
    published_at: dt.datetime
    decide_at: dt.datetime
    batch_at: dt.datetime
    features: dict
    source: str


def to_article(e: ReplayEvent) -> NewsArticle:
    """Build the ``NewsArticle`` the live path would see for an event.

    The title doubles as content; source and URL are fixed Toss placeholders.

    Args:
        e: The replay event.

    Returns:
        A news article tagged with the event's ticker only.
    """
    return NewsArticle(
        id=UUID(e.article_id),
        title=e.title,
        content=e.title,
        source="toss",
        url="https://tossinvest.com/news",
        published_at=e.published_at,
        tickers=[Ticker(value=e.ticker)],
        category=e.category,
    )


def features_of(e: ReplayEvent) -> ArticleFeatures:
    """Rebuild the stored judgment as ``ArticleFeatures``, ignoring unknown keys.

    Args:
        e: The replay event.

    Returns:
        The judgment features.
    """
    return ArticleFeatures(**{k: v for k, v in e.features.items() if k in _FEATURE_FIELDS})


def dump_events(path: Path, events: list[ReplayEvent]) -> None:
    """Write events as JSON lines, datetimes as ISO strings, creating parent directories.

    Args:
        path: Output JSONL file (overwritten).
        events: Events to write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for e in events:
            row = asdict(e)
            for k in ("published_at", "decide_at", "batch_at"):
                row[k] = row[k].isoformat()
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_events(path: Path) -> list[ReplayEvent]:
    """Read events written by ``dump_events``.

    Args:
        path: JSONL file.

    Returns:
        The events in file order.
    """
    out = []
    for line in path.open(encoding="utf-8"):
        row = json.loads(line)
        for k in ("published_at", "decide_at", "batch_at"):
            row[k] = dt.datetime.fromisoformat(row[k])
        out.append(ReplayEvent(**row))
    return out


def events_from_archive(
    rows: list[dict], poll_times: list[dt.datetime], stocks: dict[str, StockInfo]
) -> list[ReplayEvent]:
    """Events for live days from the daemon's judgment archive.

    Keeps the first row with a v2 judgment per key, ordered by ``judged_at``. Each event's
    ``batch_at`` is one second after the last judgment in the same poll.

    Args:
        rows: Judgment-archive rows (``key``, ``article_id``, ``ticker``, ``name``, ``title``,
            ``published_at``, ``judged_at`` ISO strings, ``v2`` judgment, optional ``category``).
        poll_times: Start times of the daemon's polls.
        stocks: Known stocks by six-digit code, for market and sector.

    Returns:
        Events ordered by judgment time.
    """
    first: dict[str, dict] = {}
    for r in rows:
        if r.get("v2") and r["key"] not in first:
            first[r["key"]] = r
    kept = sorted(first.values(), key=lambda r: r["judged_at"])
    polls = sorted(poll_times)

    def poll_of(ts: dt.datetime) -> int:
        """Return the index of the last poll that started at or before ``ts``.

        Args:
            ts: Judgment time.

        Returns:
            Index into the sorted poll times (-1 if before the first poll).
        """
        return bisect.bisect_right(polls, ts) - 1

    last_in_poll: dict[int, dt.datetime] = {}
    for r in kept:
        ts = dt.datetime.fromisoformat(r["judged_at"])
        last_in_poll[poll_of(ts)] = ts
    events = []
    for r in kept:
        judged = dt.datetime.fromisoformat(r["judged_at"])
        stock = stocks.get(r["ticker"])
        events.append(
            ReplayEvent(
                key=r["key"],
                article_id=r["article_id"],
                ticker=r["ticker"],
                name=r["name"],
                market=stock.market if stock else None,
                sector=stock.sector if stock else None,
                title=r["title"],
                category=r.get("category"),
                published_at=dt.datetime.fromisoformat(r["published_at"]),
                decide_at=judged,
                batch_at=last_in_poll[poll_of(judged)] + dt.timedelta(seconds=1),
                features=r["v2"],
                source="archive",
            )
        )
    return events


def median_detect_delay(rows: list[dict]) -> dt.timedelta:
    """Median publish-to-judgment delay over articles published and judged in one session.

    Args:
        rows: Judgment-archive rows with ``published_at`` and ``judged_at`` ISO strings.

    Returns:
        The median delay.

    Raises:
        ValueError: If no article was published at or after ``FIRST_POLL`` of the day it was judged.
    """
    delays = []
    for r in rows:
        pub = dt.datetime.fromisoformat(r["published_at"])
        judged = dt.datetime.fromisoformat(r["judged_at"])
        # An evening article judged the next morning waited for the open, not for detection.
        if pub.timetz().replace(tzinfo=None) >= FIRST_POLL and pub.date() == judged.date():
            delays.append((judged - pub).total_seconds())
    if not delays:
        raise ValueError("no post-open articles to measure detect delay")
    return dt.timedelta(seconds=statistics.median(delays))


def schedule_detected(
    items: list[tuple[str, str, dt.datetime]],
    day: dt.date,
    delay: dt.timedelta,
    poll_every: dt.timedelta,
    judge_gap: dt.timedelta,
) -> dict[tuple[str, str], tuple[dt.datetime, dt.datetime]]:
    """Simulate when the daemon would detect and judge articles on a day it did not run.

    Each article is seen at ``max(publish + delay, first poll)`` and lands on the next poll
    slot. Within a slot, pairs are judged ``judge_gap`` apart in publish order and the batch
    is entered one second after the last judgment.

    Args:
        items: ``(article_id, ticker, published_at)`` triples.
        day: Trading day.
        delay: Detection delay (see ``median_detect_delay``).
        poll_every: Poll interval.
        judge_gap: Time between consecutive judgments within a poll.

    Returns:
        ``{(article_id, ticker): (decide_at, batch_at)}``.
    """
    tz = items[0][2].tzinfo if items else None
    start = dt.datetime.combine(day, FIRST_POLL, tzinfo=tz)
    slots: dict[dt.datetime, list[tuple[str, str, dt.datetime]]] = {}
    for aid, ticker, pub in sorted(items, key=lambda x: x[2]):
        seen = max(pub + delay, start)
        k = -(-(seen - start) // poll_every)  # ceil
        slots.setdefault(start + k * poll_every, []).append((aid, ticker, pub))
    out = {}
    for slot, group in slots.items():
        batch = slot + (len(group) - 1) * judge_gap + dt.timedelta(seconds=1)
        for i, (aid, ticker, _) in enumerate(group):
            out[(aid, ticker)] = (slot + i * judge_gap, batch)
    return out
