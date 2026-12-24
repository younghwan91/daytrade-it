"""News pair → entry candidate: the live poller's rules, shared with replay.

`scripts/news_signal_poller.py` and `application/replay/day_replay.py` both
call these, so a backtest runs exactly the filter and signal build the live
daemon runs. Nothing here is a new rule: it is the poller's post-judgment
path (BUY-only, no-chase filter, composite signal) moved to one place.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from daytrade_it.application.signals.entry_filter import generate_no_chase_confirmation
from daytrade_it.domain.entities.news import NewsArticle
from daytrade_it.domain.entities.signal import TradingSignal
from daytrade_it.domain.services.signal_generator import SignalGenerator
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.infrastructure.brokers.base import BrokerInterface
from daytrade_it.infrastructure.external.anthropic_client import PROMPT_VERSION, ArticleFeatures
from daytrade_it.infrastructure.external.quant_airflow_db_client import (
    QuantAirflowDBClient,
    StockInfo,
)

#: No-chase basis fields copied from the filter signal onto the composite.
_BASIS_KEYS = ("prev_close", "prev_close_date", "prev_close_source")

#: The article title stored in the composite signal's metadata is cut to this length.
_ARTICLE_TITLE_MAX_CHARS = 200


@dataclass(frozen=True)
class EntryCandidate:
    """A persisted-signal-to-be with the two numbers `rank_batch` orders by.

    Attributes:
        signal: The composite BUY signal (news + no-chase confirmation).
        surprise: The judge's surprise level for the article.
        score: The news sentiment score.
    """

    signal: TradingSignal
    surprise: int
    score: float


def tradable_tickers(
    article: NewsArticle,
    stocks: dict[str, StockInfo],
    stale_before: dt.datetime,
    expires_at: dt.datetime,
    now: dt.datetime,
) -> list[tuple[Ticker, StockInfo]]:
    """Tagged tickers the daemon would judge: known stock, fresh article, session open.

    Used by both `news_signal_poller.process_article` and the replay. Published before the
    previous session closed means that session already had the chance to trade it, and the
    eval never measured such articles.

    Args:
        article: The news article with its tagged tickers.
        stocks: Known stocks by six-digit code.
        stale_before: Articles published before this are stale (previous session close).
        expires_at: End of the entry window; nothing is tradable at or after it.
        now: Current time.

    Returns:
        ``(ticker, stock)`` pairs for the article's tickers found in ``stocks``; empty when the
        article is stale or the window has closed.
    """
    if article.published_at < stale_before or now >= expires_at:
        return []
    return [(t, stocks[t.value]) for t in article.tickers if t.value in stocks]


def build_entry_candidate(
    article: NewsArticle,
    ticker: Ticker,
    features: ArticleFeatures,
    broker: BrokerInterface,
    db_client: QuantAirflowDBClient,
    gen: SignalGenerator,
    expires_at: dt.datetime,
) -> EntryCandidate | None:
    """Composite BUY for a bullish, not-extended pair, else None.

    Broker/DB errors from the no-chase filter propagate: the caller logs them
    (`news_signal_poller: entry filter failed` live, `replay: entry filter
    failed` in replay) and treats the pair as no entry.

    Args:
        article: The judged article.
        ticker: The ticker of the (article, ticker) pair.
        features: The LLM judgment for the pair.
        broker: Broker used by the no-chase filter for the current price.
        db_client: Market-data client used by the no-chase filter for the previous close.
        gen: Signal generator that builds and combines the news and entry signals.
        expires_at: Signal expiry (end of the entry window).

    Returns:
        The entry candidate, or None when the pair is not bullish, produces no news signal,
        fails the no-chase filter or does not combine.

    Raises:
        Exception: Broker and database errors from the no-chase filter propagate unchanged.
    """
    sentiment = features.to_sentiment()
    # Entries are BUY-only: KRX retail can't short, and no SELL-side rule
    # was evaluated (dev had n=6 bearish main-subject pairs).
    if not sentiment.is_bullish:
        return None
    news_signal = gen.generate_from_news(
        article.model_copy(update={"tickers": [ticker]}), sentiment
    )
    if news_signal is None:
        return None
    entry_signal = generate_no_chase_confirmation(ticker, broker, db_client, expires_at)
    if entry_signal is None:
        return None
    composite = gen.combine_signals([news_signal, entry_signal])
    if composite is None:
        return None
    composite = composite.model_copy(
        update={
            "news_article_id": article.id,
            "expires_at": expires_at,
            "metadata": {
                **composite.metadata,
                "prompt_version": PROMPT_VERSION,
                "article_title": article.title[:_ARTICLE_TITLE_MAX_CHARS],
                "subject": features.subject,
                "material_type": features.material_type,
                "surprise": features.surprise,
                "news_score": sentiment.score,
                "pre_entry_move": entry_signal.metadata["pre_entry_move"],
                # combine_signals rebuilds metadata; keep the no-chase basis so the
                # forward gate and replay parity can tell daily-close fallbacks apart.
                **{k: entry_signal.metadata[k] for k in _BASIS_KEYS if k in entry_signal.metadata},
            },
        }
    )
    return EntryCandidate(composite, int(features.surprise), float(sentiment.score))
