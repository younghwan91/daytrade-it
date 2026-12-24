"""Toss dashboard news poller for latency-sensitive news-to-signal.

Wraps ``krx_news_client.TossScraper`` (an unofficial Toss Invest dashboard
API client) with a poll loop and dedup-by-id cache. This is the *other* data
path from Task 6's ``QuantAirflowDBClient``: spike 004 concluded that
``quant-airflow`` already handles slow/batch Korean news ingestion into its
own TimescaleDB, so this client is deliberately kept separate and lighter --
a fast-cadence poller for latency-sensitive signals, not a historical store.

``TossScraper.scrape_news()`` returns only a current dashboard snapshot with
no pagination or date filter (confirmed in Task 2's spike,
``scripts/spikes/toss_reliability_spike.py`` / ``docs/spikes/002-toss-reliability.md``) --
repeated calls return the same ~76 articles until the dashboard's own content
rotates. This client polls that snapshot on an interval and only emits
articles it has not already returned, using the library's stable
``NewsArticle.id`` (``f"{source}:{md5(url)[:12]}"``, per
``krx_news_client.scrapers.base.make_article_id``).

The client has a settings-backed constructor, a ``close()`` for the
underlying HTTP client, and a free mapping function to the domain
``NewsArticle`` entity (the same shape as ``dart_client.DartClient``). The
mapping is a free function rather than a method on a Pydantic response
model, because the "response model" is ``krx_news_client``'s own
``NewsArticle`` schema, which this repo does not own and should not
subclass/monkeypatch. The live consumer is ``scripts/news_signal_poller.py``.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING
from uuid import UUID, uuid5

import httpx
from krx_news_client import Deduplicator, TossScraper
from krx_news_client import NewsArticle as KrxNewsArticle
from krx_news_client.scrapers.toss import NEWS_DETAIL_URL, extract_body_text, news_id_from_url

from daytrade_it.domain.entities.news import NewsArticle
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.shared.config import get_settings
from daytrade_it.shared.errors import error_codes
from daytrade_it.shared.errors.exceptions import TossNewsAPIError
from daytrade_it.shared.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = get_logger(__name__)

# Namespace UUID for generating deterministic article IDs from krx-news-client
# article IDs, so the same Toss article maps to the same domain entity id
# across polls/process restarts (DART uses DART_DISCLOSURE_NAMESPACE the same way).
TOSS_NEWS_NAMESPACE = UUID("b6a0f6a0-8e3b-4b1a-9b8a-6a2f2f2b9a1a")

#: Fallback used when both the library's content and summary are empty, so
#: the domain NewsArticle's ``content`` (min_length=1) is never violated.
_EMPTY_CONTENT_FALLBACK = "(no content provided by Toss)"

#: When Toss gives no summary, the domain summary is the content cut to this many characters.
_SUMMARY_FALLBACK_CHARS = 500

#: Default cap on the full-body text `extract_full_body` returns (the v4 shadow prompt's body).
FULL_BODY_MAX_CHARS = 3000

#: A full Toss outage looks like an empty snapshot: ``scrape_news()`` logs and swallows
#: each feed's failure, so all three feeds failing returns ``[]`` -- indistinguishable
#: from "no new articles" downstream. A healthy dashboard always holds dozens of
#: articles, so empty (or failed) polls for this long in a row are logged as ERROR.
#: The non-strict scrape is kept: ``strict=True`` raises on the first failed feed and
#: would drop the healthy feeds' articles for that poll.
TOSS_OUTAGE_ALERT_SECONDS = 30 * 60

#: Per-request timeout of the dashboard poll. The poller manages exits in the same loop:
#: with the library's 3 tries of 15 s per feed a failing Toss held it for 105 s
#: (2026-10-13 14:50), and could for over 150 s inside the closing exit window.
DASHBOARD_TIMEOUT_S = 5.0


def _new_seen_cache() -> Deduplicator[KrxNewsArticle]:
    """Dedup cache keyed by the library's stable ``NewsArticle.id``.

    The key is pinned explicitly (not the library default) so the dedup key
    and the uuid5 domain id stay derived from the same value.

    Returns:
        An empty ``Deduplicator`` keyed by ``NewsArticle.id``.
    """
    return Deduplicator(key=lambda a: a.id)


def dashboard_scraper() -> TossScraper:
    """``TossScraper`` for the poll: one short attempt per feed.

    A failed feed is fetched again by the next poll, and the dashboard is a snapshot, so
    nothing is lost by not retrying here. One slow feed does not drop the healthy ones.

    Returns:
        The configured scraper.
    """
    scraper = TossScraper()
    scraper.max_retries = 1
    scraper.timeout = DASHBOARD_TIMEOUT_S
    return scraper


def map_toss_article_to_domain(article: KrxNewsArticle) -> NewsArticle:
    """Convert a ``krx_news_client`` Toss ``NewsArticle`` to the domain entity.

    Generates a deterministic UUID from the library's stable article id
    (``source:url-hash``) for consistency across polls, same pattern as
    ``dart_client.map_dart_disclosure_to_domain()``. Tickers that fail
    ``Ticker`` validation are dropped (logged at debug).

    Args:
        article: Article as returned by ``TossScraper.scrape_news()``.

    Returns:
        The domain ``NewsArticle``; ``content`` falls back to summary, then
        title, then a placeholder so it is never empty.
    """
    article_id = uuid5(TOSS_NEWS_NAMESPACE, article.id)

    content = article.content or article.summary or article.title or _EMPTY_CONTENT_FALLBACK
    summary = article.summary or (
        article.content[:_SUMMARY_FALLBACK_CHARS] if article.content else None
    )

    valid_tickers: list[Ticker] = []
    for ticker_str in article.tickers:
        try:
            valid_tickers.append(Ticker(value=ticker_str))
        except ValueError:
            logger.debug(
                "Skipping invalid ticker from Toss article",
                ticker=ticker_str,
                article_id=article.id,
            )

    return NewsArticle(
        id=article_id,
        title=article.title,
        content=content,
        summary=summary,
        source=article.source.value,
        url=article.url,
        published_at=article.published_at,
        tickers=valid_tickers,
        category=article.category.value,
    )


class TossNewsClient:
    """Poll loop + dedup cache over ``krx_news_client.TossScraper``.

    Example:
        >>> async with TossNewsClient() as client:
        ...     new_articles = await client.poll_once()
        ...     for article in new_articles:
        ...         print(article.title)
    """

    def __init__(
        self,
        poll_interval: float | None = None,
        scraper: TossScraper | None = None,
    ) -> None:
        """Initialize the Toss news client.

        Args:
            poll_interval: Seconds between polls in ``poll_forever``. Falls
                back to ``settings.krx_news.toss_poll_interval_seconds``
                (conservative, few-minutes-range default -- see that
                setting's docstring for why).
            scraper: Injectable ``TossScraper`` instance, primarily for
                tests (to substitute a fake that raises on demand).
        """
        settings = get_settings().krx_news
        self.poll_interval = (
            poll_interval if poll_interval is not None else settings.toss_poll_interval_seconds
        )
        self._scraper = scraper or dashboard_scraper()
        self._seen = _new_seen_cache()
        self._empty_streak = 0
        self._empty_since = 0.0  # monotonic time of the first poll of the streak
        self._outage_alerts = 0  # alerts already logged in this streak

        logger.info("TossNewsClient initialized", poll_interval=self.poll_interval)

    async def __aenter__(self) -> TossNewsClient:
        """Enter the async context.

        Returns:
            This client.
        """
        return self

    async def __aexit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        """Close the scraper on context exit; exceptions are not suppressed.

        Args:
            exc_type: Exception type raised in the block, or None.
            exc_val: Exception instance raised in the block, or None.
            exc_tb: Traceback of the exception, or None.
        """
        await self.close()

    async def close(self) -> None:
        """Close the underlying scraper's HTTP client."""
        await self._scraper.close()

    def clear_seen_ids(self) -> None:
        """Clear the dedup cache. Useful for tests or a deliberate resync."""
        self._seen = _new_seen_cache()

    @property
    def seen_count(self) -> int:
        """Number of distinct article ids seen so far this session."""
        return len(self._seen)

    @property
    def empty_poll_streak(self) -> int:
        """Consecutive polls that fetched no article at all (or raised)."""
        return self._empty_streak

    def _record_fetch(self, fetched: int) -> None:
        """Track consecutive empty polls and escalate a long run to an ERROR log.

        The first empty poll is a WARNING; then one ERROR per ``TOSS_OUTAGE_ALERT_SECONDS``
        of elapsed time, so a full-day outage keeps alerting. Time is measured, not derived
        from ``poll_interval``: the poller's loop polls less often than that setting asks.
        The first non-empty poll after an alert logs the recovery.

        Args:
            fetched: Articles in this poll's snapshot (0 when the poll raised).
        """
        if fetched > 0:
            if self._outage_alerts:
                logger.info("Toss news feed recovered", empty_polls=self._empty_streak)
            self._empty_streak = self._outage_alerts = 0
            return
        now = time.monotonic()
        if self._empty_streak == 0:
            self._empty_since = now
            logger.warning("Toss news poll fetched no articles", empty_polls=1)
        self._empty_streak += 1
        elapsed = now - self._empty_since
        if elapsed >= TOSS_OUTAGE_ALERT_SECONDS * (self._outage_alerts + 1):
            self._outage_alerts += 1
            logger.error(
                "Toss news: no articles in consecutive polls -- Toss feeds down?",
                empty_polls=self._empty_streak,
                minutes=round(elapsed / 60),
            )

    async def poll_once(self) -> list[NewsArticle]:
        """Fetch the current Toss dashboard snapshot and return only new articles.

        Returns:
            Domain articles whose library id was not returned by an earlier
            poll of this client; they are added to the dedup cache. An article
            the domain model rejects is logged and left out.

        Raises:
            TossNewsAPIError: If the underlying scraper call raises. Per-feed
                errors inside ``TossScraper.scrape_news()`` are already
                caught and logged by the library itself (it degrades
                gracefully per feed type) -- this only fires for failures
                that escape that internal handling, e.g. an unexpected
                exception constructing the request. Both an empty snapshot and
                a raise count toward the outage alert (``_record_fetch``).
        """
        try:
            raw_articles = await self._scraper.scrape_news()
        except Exception as exc:  # noqa: BLE001 -- wrap any failure shape uniformly
            logger.warning("Toss news poll failed", error=str(exc))
            self._record_fetch(0)
            raise TossNewsAPIError(
                message=f"Toss dashboard news request failed: {exc}",
                error_code=error_codes.TOSS_NEWS_API_ERROR,
            ) from exc

        self._record_fetch(len(raw_articles))
        new_articles = self._seen.filter_new(raw_articles)

        logger.info(
            "Toss news poll complete",
            fetched=len(raw_articles),
            new=len(new_articles),
            seen_total=len(self._seen),
        )

        # `filter_new` has already marked the whole batch seen: letting one article the
        # domain rejects (e.g. an over-long title) raise would lose the others for good.
        mapped: list[NewsArticle] = []
        for raw in new_articles:
            try:
                mapped.append(map_toss_article_to_domain(raw))
            except ValueError as exc:
                logger.warning(
                    "Toss news article skipped: not mappable",
                    article=raw.id,
                    error=str(exc),
                )
        return mapped

    async def poll_forever(
        self,
        max_iterations: int | None = None,
    ) -> AsyncIterator[list[NewsArticle]]:
        """Poll on ``self.poll_interval``, yielding newly-seen articles each time.

        Args:
            max_iterations: Stop after this many polls (mainly for tests).
                ``None`` polls indefinitely until the caller stops iterating
                or an exception propagates.

        Yields:
            The list of new (not previously seen) domain articles for each poll.
        """
        iteration = 0
        while max_iterations is None or iteration < max_iterations:
            yield await self.poll_once()
            iteration += 1
            if max_iterations is None or iteration < max_iterations:
                await asyncio.sleep(self.poll_interval)


# --- Article detail (full body) ---------------------------------------------

#: Toss's article-modal endpoint (owned by ``krx_news_client`` since 0.4.0).
#: Unlike the dashboard feed (~300-char summaries), it returns the full body
#: as typed blocks plus the publisher's original URL, Toss's own sentiment
#: label, and all related stock codes -- the same shape for every publisher.
TOSS_NEWS_DETAIL_URL = NEWS_DETAIL_URL

#: Toss newsId (e.g. "yna_AKR20260913056700017") from an article URL, or None.
news_id_from_article_url = news_id_from_url


#: Timeout of one article-detail request on the live path, seconds.
DETAIL_TIMEOUT_S = 15.0


def detail_scraper() -> TossScraper:
    """``TossScraper`` for the live detail fetch: one attempt, no throttle sleep.

    The library defaults (0.5-1.5s random gap between requests, retries with
    backoff on 429/5xx) suit backfills; the poller judges each article against
    a signal expiry, so a slow or failing detail just means "judge on the
    summary" -- ``fetch_article_detail`` returns None and the article goes on.
    """
    scraper = TossScraper()
    scraper.min_delay = 0
    scraper.max_delay = 0
    scraper.max_retries = 1
    scraper.timeout = DETAIL_TIMEOUT_S
    return scraper


async def fetch_article_detail(scraper: TossScraper, url: str) -> dict | None:
    """Raw Toss article detail payload for an article URL, or None if unavailable.

    The request and ``result.kr`` extraction are
    ``TossScraper.fetch_article_detail_raw`` (krx-news-client >= 0.5.0). The
    *raw* dict is kept rather than the parsed ``NewsArticle`` because the live
    poller archives it under ``data/toss_detail/`` in the same shape as the
    eval cache (typed body blocks included). Pass ``detail_scraper()`` so the
    live path has no throttle or retry sleeps.

    Args:
        scraper: Scraper from ``detail_scraper()``, shared across articles.
        url: Toss article URL to derive the ``newsId`` from.

    Returns:
        ``{"news_id": ..., **result.kr}``, or None when the URL has no news id,
        the article does not exist, the request fails or is blocked
        (``TossBlockedError``), the body is not JSON, or ``result.kr`` is
        missing/empty. Never raises for those cases: an HTML/WAF page served
        with 200 used to escape as JSONDecodeError and kill the poller's whole
        batch (audit A-03).
    """
    news_id = news_id_from_url(url)
    if news_id is None:
        return None
    try:
        detail = await scraper.fetch_article_detail_raw(news_id)
    except (httpx.HTTPError, ValueError) as exc:
        # ValueError covers TossBlockedError/TossResponseError and a non-JSON body.
        logger.warning("Toss news detail request failed", news_id=news_id, error=str(exc))
        return None
    if detail is None:
        return None
    return {"news_id": news_id, **detail}


def extract_full_body(detail: dict, max_chars: int = FULL_BODY_MAX_CHARS) -> str:
    """Article text from a detail payload: body blocks only, HTML tags stripped.

    Args:
        detail: Payload returned by ``fetch_article_detail``.
        max_chars: Truncate the text to this many characters.

    Returns:
        The body text from ``krx_news_client``'s ``extract_body_text``,
        truncated to ``max_chars``.
    """
    return extract_body_text(detail.get("content"))[:max_chars]
