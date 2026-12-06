"""Judgment-log rows the poller writes match `judgment_schema` exactly."""

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter

from daytrade_it.application.news.judgment_schema import JudgedRow, PrefilterSkippedRow
from tests.unit.scripts import test_news_signal_poller as poller_scenarios

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "scripts"))

import news_signal_poller  # noqa: E402


def _rows(root: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for path in sorted(root.glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _check(row: dict[str, Any], schema: Any) -> None:
    assert next(iter(row)) == "key"
    record = {k: v for k, v in row.items() if k != "key"}
    assert tuple(record) == tuple(schema.__annotations__), "keys or key order drifted"
    TypeAdapter(schema).validate_python(record, strict=True)


async def test_judged_rows_of_the_paper_scenario_match_the_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await poller_scenarios.test_paper_pair_skips_the_signal_db_and_dedups_in_memory(
        tmp_path, monkeypatch
    )
    rows = _rows(tmp_path)
    assert rows
    for row in rows:
        _check(row, JudgedRow)


async def test_prefilter_skipped_row_matches_the_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    def must_not_run(*args: object, **kwargs: object) -> None:
        raise AssertionError("a skipped pair must not reach the judge or the DB")

    monkeypatch.setenv("DAYTRADE_NEWS_PREFILTER", "1")
    monkeypatch.setattr(news_signal_poller, "UnitOfWork", must_not_run)
    ticker = Ticker(value="005930")
    article = NewsArticle(
        title="[표] 코스피 순매수 상위",
        content="본문",
        source="toss",
        url="https://example.com/a",
        published_at=dt.datetime.now(dt.UTC),
        tickers=[ticker],
    )
    judgments = news_signal_poller.JudgmentLog(tmp_path, dt.date.today())
    await news_signal_poller.process_pair(
        article,
        ticker,
        StockInfo(code="005930", name="삼성전자", market="KOSPI"),
        claude=object(),
        broker=object(),
        db_client=object(),
        gen=object(),
        db=object(),
        expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
        trader=None,
        judgments=judgments,
        full_body_text=None,
    )
    [row] = _rows(tmp_path)
    _check(row, PrefilterSkippedRow)
    assert (row["prefilter_reason"], row["prefilter_tag"]) == ("roundup:표", "표")
