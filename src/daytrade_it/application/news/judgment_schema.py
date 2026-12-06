"""Row schemas of the news judgment log (`data/news_judgments[_paper]/<date>.jsonl`).

``scripts/news_signal_poller.JudgmentLog.append(key, record)`` writes
``{"key": key, **record}`` per (article, ticker) pair, judged or skipped by the
prefilter. Backtests replay this archive as "the pool live actually judged", so the
two row shapes below are a contract with ``scripts/eval``.

Plain dicts at runtime (no validation on write or read);
``tests/unit/application/news/test_judgment_schema.py`` checks rows the poller writes.
"""

from typing import Literal, TypedDict


class JudgedFeatures(TypedDict):
    """``ArticleFeatures`` as ``dataclasses.asdict`` gives it, plus its ``score()``.

    Attributes:
        subject: ``main``/``partial``/``mention``.
        reports_price_move: Whether the article mainly reports a past price move.
        material_type: One of ``anthropic_client.MATERIAL_TYPES``.
        persistence: ``one_off``/``multi_quarter``/``structural``.
        specificity: 0-3.
        freshness: ``repeat``/``follow_up``/``new``.
        surprise: 0-2.
        sentiment_direction: -1, 0 or 1.
        sentiment_strength: 0-3.
        scale_vs_size: ``unknown``/``small``/``medium``/``large``.
        score: ``ArticleFeatures.score()``, in [-1, 1].
    """

    subject: str
    reports_price_move: bool
    material_type: str
    persistence: str
    specificity: int
    freshness: str
    surprise: int
    sentiment_direction: int
    sentiment_strength: int
    scale_vs_size: str
    score: float


class JudgedRow(TypedDict):
    """A pair the judge scored (the ``key`` column is added by ``JudgmentLog``).

    Attributes:
        article_id: The article's UUID.
        ticker: Six-digit KRX code.
        name: Company name from the stock master.
        title: Article title.
        category: Toss category, or None.
        published_at: Publication time (ISO 8601).
        judged_at: Judgment time (ISO 8601, KST).
        full_body_chars: Length of the fetched full body (0 when none).
        v2: The live prompt-v2 judgment.
        v4_shadow: The full-body v4 shadow judgment, or None when it did not run.
    """

    article_id: str
    ticker: str
    name: str
    title: str
    category: str | None
    published_at: str
    judged_at: str
    full_body_chars: int
    v2: JudgedFeatures
    v4_shadow: JudgedFeatures | None


class PrefilterSkippedRow(TypedDict):
    """A pair the mention prefilter skipped before any model call.

    Attributes:
        article_id: The article's UUID.
        ticker: Six-digit KRX code.
        name: Company name from the stock master.
        title: Article title.
        category: Toss category, or None.
        published_at: Publication time (ISO 8601).
        judged_at: Skip time (ISO 8601, KST).
        full_body_chars: Always 0.
        prefilter_skipped: Always True.
        prefilter_reason: ``skip_reason``'s value (``roundup:<tag>``, ``fanout:<n>``,
            ``index:<token>:<n>``).
        prefilter_tag: The roundup tag for ``roundup:`` reasons, else None.
        v2: Always None.
        v4_shadow: Always None.
    """

    article_id: str
    ticker: str
    name: str
    title: str
    category: str | None
    published_at: str
    judged_at: str
    full_body_chars: int
    prefilter_skipped: Literal[True]
    prefilter_reason: str
    prefilter_tag: str | None
    v2: None
    v4_shadow: None


#: What ``JudgmentLog.append`` accepts as ``record``.
JudgmentRecord = JudgedRow | PrefilterSkippedRow
