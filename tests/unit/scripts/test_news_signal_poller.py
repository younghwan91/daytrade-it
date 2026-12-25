"""JudgmentLog: every judged pair recorded once per day, restart-safe."""

import datetime as dt
import sys
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from news_signal_poller import JudgmentLog  # noqa: E402


def test_judgment_log_appends_and_dedups_across_restart(tmp_path: Path) -> None:
    day = dt.date(2026, 9, 14)
    log = JudgmentLog(tmp_path, day)
    assert not log.seen("a|005930")
    log.append("a|005930", {"v2": {"score": 0.3}, "v4_shadow": None})
    assert log.seen("a|005930")

    restarted = JudgmentLog(tmp_path, day)
    assert restarted.seen("a|005930")
    assert not restarted.seen("a|000660")
    assert len((tmp_path / "2026-09-14.jsonl").read_text(encoding="utf-8").splitlines()) == 1


def test_judgment_log_skips_a_broken_line_and_appends_after_a_truncated_one(
    tmp_path: Path,
) -> None:
    """#19: one bad line used to raise on every restart (5 s loop until 15:30)."""
    path = tmp_path / "2026-09-14.jsonl"
    path.write_text(
        '{"key": "a|005930", "v2": null}\n'
        '{"key": "b|0006\n'  # cut mid-write
        "[1, 2]\n"  # valid JSON, not a row
        '{"v2": null}\n'  # no key
        '{"key": "c|035420", "v2": null}\n'
        '{"key": "d|0005',  # truncated last line, no newline
        encoding="utf-8",
    )
    log = JudgmentLog(tmp_path, dt.date(2026, 9, 14))
    assert log.seen("a|005930") and log.seen("c|035420")
    assert not log.seen("b|000660")

    log.append("e|051910", {"v2": {"score": 0.3}, "v4_shadow": None})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[-2] == '{"key": "d|0005'  # the broken row stays alone on its line
    assert lines[-1].startswith('{"key": "e|051910"')
    assert JudgmentLog(tmp_path, dt.date(2026, 9, 14)).seen("e|051910")


async def test_enter_batch_enters_by_surprise_and_survives_a_failure() -> None:
    import datetime as dt

    from news_signal_poller import enter_batch

    from daytrade_it.domain.entities.signal import SignalDirection, SignalSource, TradingSignal
    from daytrade_it.domain.value_objects import Confidence, Ticker

    def sig(code: str) -> TradingSignal:
        return TradingSignal(
            ticker=Ticker(value=code),
            direction=SignalDirection.BUY,
            confidence=Confidence(value=0.8),
            source=SignalSource.COMPOSITE,
            expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(hours=1),
        )

    class Trader:
        def __init__(self) -> None:
            self.entered: list[str] = []

        async def enter(self, signal: TradingSignal) -> None:
            self.entered.append(signal.ticker.value)
            if signal.ticker.value == "000002":
                raise RuntimeError("broker down")

    trader = Trader()
    await enter_batch(
        trader, [(sig("000001"), 0, 0.9), (sig("000002"), 2, 0.3), (sig("000003"), 1, 0.4)]
    )  # type: ignore[arg-type]
    assert trader.entered == ["000002", "000003", "000001"]


def test_second_instance_returns_before_touching_the_broker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    import news_signal_poller
    from krx_quant_core.execution.oms import InstanceLock

    lock_path = tmp_path / "auto_trader" / "poller.lock"
    monkeypatch.setattr(news_signal_poller, "POLLER_LOCK_PATH", lock_path)

    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("a second instance must not build clients")

    for name in ("DatabaseManager", "KiwoomAPI", "KiwoomBroker"):
        monkeypatch.setattr(news_signal_poller, name, boom)

    with InstanceLock(lock_path):  # the first (running) poller
        asyncio.run(
            news_signal_poller.run(
                once=True, stop_at=dt.time(15, 20), execute=True, confirm_real=True
            )
        )


def test_paper_and_confirm_real_are_mutually_exclusive() -> None:
    from news_signal_poller import build_parser, parse_args

    with pytest.raises(SystemExit):
        parse_args(build_parser(), ["--execute", "--paper", "--confirm-real"])
    with pytest.raises(SystemExit):
        parse_args(build_parser(), ["--paper"])  # paper trading needs --execute

    args = parse_args(build_parser(), ["--execute", "--paper"])
    assert args.paper and not args.confirm_real
    live = parse_args(build_parser(), ["--execute", "--confirm-real"])
    assert live.confirm_real and not live.paper


class _RecordingLogger:
    def __init__(self) -> None:
        self.records: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):  # noqa: ANN204
        def log(event: str, **kw: object) -> None:
            self.records.append((level, event, kw))

        return log


def test_lock_path_is_anchored_to_the_repo_root() -> None:
    import news_signal_poller

    repo = Path(news_signal_poller.__file__).resolve().parents[1]
    assert repo / "data" / "auto_trader" / "poller.lock" == news_signal_poller.POLLER_LOCK_PATH


def test_second_instance_logs_error_with_holder_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import os

    import news_signal_poller
    from krx_quant_core.execution.oms import InstanceLock

    lock_path = tmp_path / "poller.lock"
    monkeypatch.setattr(news_signal_poller, "POLLER_LOCK_PATH", lock_path)
    log = _RecordingLogger()
    monkeypatch.setattr(news_signal_poller, "logger", log)

    with InstanceLock(lock_path):
        asyncio.run(
            news_signal_poller.run(
                once=True, stop_at=dt.time(15, 20), execute=True, confirm_real=True
            )
        )

    [(level, _event, kw)] = log.records
    assert level == "error"
    assert kw["holder_pid"] == str(os.getpid())
    assert kw["lock"] == str(lock_path)


def test_live_poller_does_not_import_the_paper_broker() -> None:
    # Only daytrade's adapter is checked: krx_quant_core.execution/__init__
    # re-exports PaperBroker, so importing InstanceLock loads core's paper
    # module regardless (import only -- nothing is constructed).
    import subprocess

    scripts = Path(__file__).resolve().parents[3] / "scripts"
    code = (
        f"import sys; sys.path.insert(0, {str(scripts)!r}); import news_signal_poller; "
        "bad = [m for m in sys.modules if m.endswith('core_paper_broker')]; "
        "print(bad); sys.exit(bool(bad))"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


async def test_paper_pair_skips_the_signal_db_and_dedups_in_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import news_signal_poller
    from news_signal_poller import process_pair

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.entities.signal import SignalDirection, SignalSource, TradingSignal
    from daytrade_it.domain.services.signal_generator import SignalConfig, SignalGenerator
    from daytrade_it.domain.value_objects import Confidence, Ticker
    from daytrade_it.infrastructure.external.anthropic_client import ArticleFeatures
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    def no_db(*args: object, **kwargs: object) -> None:
        raise AssertionError("paper mode must not touch the signal DB")

    monkeypatch.setattr(news_signal_poller, "UnitOfWork", no_db)
    monkeypatch.setattr(news_signal_poller, "_scoring_failures", 5)
    log = _RecordingLogger()
    monkeypatch.setattr(news_signal_poller, "logger", log)
    ticker = Ticker(value="005930")
    expires = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)

    def entry(tk, broker, db_client, expires_at):  # noqa: ANN001, ANN202
        return TradingSignal(
            ticker=tk,
            direction=SignalDirection.BUY,
            confidence=Confidence(value=0.6),
            source=SignalSource.TECHNICAL,
            expires_at=expires_at,
            metadata={
                "pre_entry_move": 0.01,
                "prev_close": "3600",
                "prev_close_date": "2026-10-12",
                "prev_close_source": "daily_fallback",
            },
        )

    # The no-chase filter is called from the shared candidate builder
    # (`news_entry.build_entry_candidate`), the same function replay runs.
    from daytrade_it.application.signals import news_entry

    monkeypatch.setattr(news_entry, "generate_no_chase_confirmation", entry)

    class Claude:
        calls = 0

        async def score_article(self, **kw: object) -> ArticleFeatures:
            Claude.calls += 1
            return ArticleFeatures(
                subject="main",
                reports_price_move=False,
                material_type="contract",
                persistence="structural",
                specificity=3,
                freshness="new",
                surprise=2,
                sentiment_direction=1,
                sentiment_strength=3,
                scale_vs_size="large",
            )

    article = NewsArticle(
        title="삼성전자, 5조원 규모 공급계약 체결",
        content="본문",
        source="toss",
        url="https://example.com/a",
        published_at=dt.datetime.now(dt.UTC),
        tickers=[ticker],
    )
    stock = StockInfo(code="005930", name="삼성전자", market="KOSPI")
    paper_seen: set[str] = set()
    pending: list = []
    kw = dict(  # noqa: C408 -- keyword names mirror process_pair's signature
        claude=Claude(),
        broker=object(),
        db_client=object(),
        gen=SignalGenerator(SignalConfig(min_confidence=0.0)),
        db=object(),
        expires_at=expires,
        trader=object(),
        full_body_text=None,
        pending=pending,
        paper_seen=paper_seen,
    )

    await process_pair(
        article, ticker, stock, judgments=JudgmentLog(tmp_path, dt.date.today()), **kw
    )
    assert len(pending) == 1
    assert news_signal_poller._scoring_failures == 0  # a success resets the failure streak
    assert paper_seen == {f"{article.id}|005930"}
    # The composite keeps the no-chase basis (combine_signals rebuilds metadata) and the
    # PERSISTED log carries it, so the forward gate can count daily-close fallbacks.
    assert pending[0][0].metadata["prev_close_source"] == "daily_fallback"
    assert pending[0][0].metadata["prev_close"] == "3600"
    [persisted] = [kw for _l, ev, kw in log.records if ev.endswith("SIGNAL PERSISTED")]
    assert (persisted["prev_close"], persisted["prev_close_source"]) == ("3600", "daily_fallback")

    # A restart that lost the judgment log still doesn't re-enter the pair.
    await process_pair(
        article, ticker, stock, judgments=JudgmentLog(tmp_path / "x", dt.date.today()), **kw
    )
    assert len(pending) == 1


@pytest.mark.parametrize("paper", [False, True])
async def test_scoring_failure_stop_file_is_live_only_in_live_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, paper: bool
) -> None:
    """e02949e's consecutive-failure STOP: live writes data/live_STOP as before;
    paper writes data/paper_STOP and never the live kill file."""
    from uuid import uuid4

    import news_signal_poller

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    live_stop = tmp_path / "live_STOP"
    paper_stop = tmp_path / "paper_STOP"
    monkeypatch.setattr(news_signal_poller, "KILL_SWITCH_PATH", live_stop)
    monkeypatch.setattr(news_signal_poller, "PAPER_KILL_SWITCH_PATH", paper_stop)
    monkeypatch.setattr(news_signal_poller, "_scoring_failures", 0)

    class _Rows:
        def first(self) -> None:
            return None

    class _Session:
        async def execute(self, *_: object) -> _Rows:
            return _Rows()

    class _Uow:
        session = _Session()

        def __init__(self, db: object) -> None: ...

        async def __aenter__(self) -> "_Uow":
            return self

        async def __aexit__(self, *_: object) -> None: ...

    monkeypatch.setattr(news_signal_poller, "UnitOfWork", _Uow)

    class _Boom:
        async def score_article(self, **_: object) -> None:
            raise RuntimeError("credit balance is too low")

    ticker = Ticker(value="005930")
    judgments = JudgmentLog(tmp_path / "j", dt.date(2026, 9, 17))
    for _ in range(news_signal_poller.SCORING_FAILURE_LIMIT):
        article = NewsArticle(
            id=uuid4(),
            title="삼성전자 공급계약",
            content="본문",
            source="toss",
            url="https://example.invalid/1",
            published_at=dt.datetime.now(dt.UTC),
            tickers=[ticker],
        )
        await news_signal_poller.process_pair(
            article,
            ticker,
            StockInfo(code="005930", name="삼성전자"),
            claude=_Boom(),
            broker=object(),
            db_client=object(),
            gen=object(),
            db=object(),
            expires_at=dt.datetime.now(dt.UTC),
            trader=None,
            judgments=judgments,
            full_body_text=None,
            paper_seen=set() if paper else None,
        )

    assert live_stop.exists() is (not paper)
    assert paper_stop.exists() is paper


async def test_scoring_failure_stop_rearms_after_the_file_is_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#17 / A-12: the auto-stop used `==`, so it armed once per process. After a human
    deleted paper_STOP while judging still failed, the counter was already past the limit
    and nothing stopped the run again. Now every failure at or past the limit re-arms it."""
    from uuid import uuid4

    import news_signal_poller

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    paper_stop = tmp_path / "paper_STOP"
    monkeypatch.setattr(news_signal_poller, "KILL_SWITCH_PATH", tmp_path / "live_STOP")
    monkeypatch.setattr(news_signal_poller, "PAPER_KILL_SWITCH_PATH", paper_stop)
    monkeypatch.setattr(news_signal_poller, "_scoring_failures", 0)

    class _Boom:
        async def score_article(self, **_: object) -> None:
            raise RuntimeError("credit balance is too low")

    ticker = Ticker(value="005930")
    judgments = JudgmentLog(tmp_path / "j", dt.date(2026, 9, 17))

    async def fail_once() -> None:
        article = NewsArticle(
            id=uuid4(),
            title="삼성전자 공급계약",
            content="본문",
            source="toss",
            url="https://example.invalid/1",
            published_at=dt.datetime.now(dt.UTC),
            tickers=[ticker],
        )
        await news_signal_poller.process_pair(
            article,
            ticker,
            StockInfo(code="005930", name="삼성전자"),
            claude=_Boom(),
            broker=object(),
            db_client=object(),
            gen=object(),
            db=object(),
            expires_at=dt.datetime.now(dt.UTC),
            trader=None,
            judgments=judgments,
            full_body_text=None,
            paper_seen=set(),
        )

    for _ in range(news_signal_poller.SCORING_FAILURE_LIMIT):
        await fail_once()
    assert paper_stop.exists()

    paper_stop.unlink()  # a human clears the stop; the cause is not fixed
    await fail_once()
    assert news_signal_poller._scoring_failures > news_signal_poller.SCORING_FAILURE_LIMIT
    assert paper_stop.exists()
    first_body = paper_stop.read_text()

    await fail_once()  # an existing stop file is not rewritten on every failure
    assert paper_stop.read_text() == first_body


async def test_transient_retry_counts_toward_the_failure_stop_once_per_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #18: a 529 that recovers on retry is not a scoring failure; one that
    exhausts the retries is one failure, not one per HTTP attempt."""
    import json
    from uuid import uuid4

    import httpx
    import news_signal_poller

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.external.anthropic_client import AnthropicClient
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    monkeypatch.setattr(news_signal_poller, "KILL_SWITCH_PATH", tmp_path / "live_STOP")
    monkeypatch.setattr(news_signal_poller, "PAPER_KILL_SWITCH_PATH", tmp_path / "paper_STOP")
    monkeypatch.setattr(
        news_signal_poller, "_pin_for_tick_collection", lambda *_args, **_kwargs: None
    )
    monkeypatch.setattr(news_signal_poller, "_scoring_failures", 0)

    neutral = {
        "subject": "main",
        "reports_price_move": False,
        "material_type": "수주",
        "persistence": "one_off",
        "specificity": 1,
        "freshness": "new",
        "surprise": 0,
        "sentiment_direction": 0,
        "sentiment_strength": 0,
        "scale_vs_size": "unknown",
    }
    replies = [529, 200, 529, 529, 529]
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        status = replies.pop(0)
        calls.append(status)
        if status == 200:
            text = json.dumps(neutral, ensure_ascii=False)
            return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})
        return httpx.Response(status, json={"type": "error"})

    async def no_sleep(_seconds: float) -> None:
        return None

    claude = AnthropicClient(api_key="test-key", sleep=no_sleep)
    await claude.close()
    claude._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    ticker = Ticker(value="005930")
    judgments = JudgmentLog(tmp_path / "j", dt.date(2026, 9, 17))

    async def judge_one() -> None:
        article = NewsArticle(
            id=uuid4(),
            title="삼성전자 공급계약",
            content="본문",
            source="toss",
            url="https://example.invalid/1",
            published_at=dt.datetime.now(dt.UTC),
            tickers=[ticker],
        )
        await news_signal_poller.process_pair(
            article,
            ticker,
            StockInfo(code="005930", name="삼성전자"),
            claude=claude,
            broker=object(),
            db_client=object(),
            gen=object(),
            db=object(),
            expires_at=dt.datetime.now(dt.UTC),
            trader=None,
            judgments=judgments,
            full_body_text=None,
            paper_seen=set(),
        )

    async with claude:
        await judge_one()  # 529 -> 200
        assert calls == [529, 200]
        assert news_signal_poller._scoring_failures == 0

        await judge_one()  # 529 x3, retries exhausted
        assert calls == [529, 200, 529, 529, 529]
        assert news_signal_poller._scoring_failures == 1

    assert not (tmp_path / "paper_STOP").exists()
    assert not (tmp_path / "live_STOP").exists()


def test_paper_lock_is_separate_and_repo_anchored() -> None:
    import news_signal_poller

    repo = Path(news_signal_poller.__file__).resolve().parents[1]
    paper_lock = news_signal_poller.PAPER_POLLER_LOCK_PATH
    live_lock = news_signal_poller.POLLER_LOCK_PATH
    assert paper_lock == repo / "data" / "auto_trader_paper" / "poller.lock"
    assert live_lock == repo / "data" / "auto_trader" / "poller.lock"


@pytest.mark.parametrize("held, paper", [("live", True), ("paper", False)])
def test_live_and_paper_locks_do_not_block_each_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, held: str, paper: bool
) -> None:
    """A paper run never idles the live daemon, and vice versa: holding one
    mode's lock, the other mode gets past the lock (to building its clients)."""
    import asyncio

    import news_signal_poller
    from krx_quant_core.execution.oms import InstanceLock

    live_lock = tmp_path / "auto_trader" / "poller.lock"
    paper_lock = tmp_path / "auto_trader_paper" / "poller.lock"
    monkeypatch.setattr(news_signal_poller, "POLLER_LOCK_PATH", live_lock)
    monkeypatch.setattr(news_signal_poller, "PAPER_POLLER_LOCK_PATH", paper_lock)

    class _PastTheLock(Exception):
        pass

    def reached(*args: object, **kwargs: object) -> None:
        raise _PastTheLock

    monkeypatch.setenv("GPTQ_DATABASE_URL", "postgresql+asyncpg://unused/unused")
    monkeypatch.setattr(news_signal_poller, "DatabaseManager", reached)

    with InstanceLock(live_lock if held == "live" else paper_lock):
        with pytest.raises(_PastTheLock):
            asyncio.run(
                news_signal_poller.run(
                    once=True,
                    stop_at=dt.time(15, 20),
                    execute=True,
                    confirm_real=not paper,
                    paper=paper,
                )
            )
        # ...and the same mode is still refused while its own lock is held.
        asyncio.run(
            news_signal_poller.run(
                once=True,
                stop_at=dt.time(15, 20),
                execute=True,
                confirm_real=held == "live",
                paper=held == "paper",
            )
        )


class _FailingKrQuant:
    """kr_quant client whose every read raises, as on a DB outage or statement timeout."""

    def __init__(self, *a: object, **kw: object) -> None:
        self.closed = False

    def _fail(self, *a: object, **kw: object) -> None:
        from daytrade_it.shared.errors.exceptions import DatabaseError

        raise DatabaseError(message="canceling statement due to statement timeout")

    get_regular_session_close = _fail
    get_stock_master = _fail
    get_adjusted_daily_bars = _fail

    def close(self) -> None:
        self.closed = True


def test_startup_basis_line_survives_a_failing_regular_close_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M1: the diagnostic query raising must not kill startup (the wrapper restarted it every
    5 s, reconnecting Kiwoom each time); the `no_chase_basis` line is logged before it."""
    import news_signal_poller

    log = _RecordingLogger()
    monkeypatch.setattr(news_signal_poller, "logger", log)
    day = news_signal_poller.REGULAR_CLOSE_FROM
    news_signal_poller.log_no_chase_basis(_FailingKrQuant(), day, day - dt.timedelta(days=1))
    levels = [(lvl, kw.get("no_chase_basis")) for lvl, _ev, kw in log.records]
    assert levels == [("info", "regular"), ("exception", None)]

    log.records.clear()
    before = day - dt.timedelta(days=1)
    news_signal_poller.log_no_chase_basis(_FailingKrQuant(), before, before)
    assert log.records[0][2]["no_chase_basis"] == "daily"


def test_startup_db_failure_disconnects_the_broker_and_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    import news_signal_poller

    events: list[str] = []

    class Broker:
        def __init__(self, api: object) -> None:
            pass

        def connect(self) -> bool:
            events.append("connect")
            return True

        def disconnect(self) -> None:
            events.append("disconnect")

    monkeypatch.setenv("GPTQ_DATABASE_URL", "postgresql://x/y")  # pragma: allowlist secret
    monkeypatch.setenv("KIWOOM_APP_KEY", "k")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
    monkeypatch.setattr(news_signal_poller, "DatabaseManager", lambda **_kw: object())
    monkeypatch.setattr(news_signal_poller, "KiwoomAPI", lambda **_kw: object())
    monkeypatch.setattr(news_signal_poller, "KiwoomBroker", Broker)
    monkeypatch.setattr(news_signal_poller, "QuantAirflowDBClient", _FailingKrQuant)
    monkeypatch.setattr(news_signal_poller, "logger", _RecordingLogger())
    asyncio.run(
        news_signal_poller._run_locked(
            once=True,
            stop_at=dt.time(15, 20),
            execute=False,
            confirm_real=False,
            exits_until=dt.time(15, 30),
            paper=True,
        )
    )
    assert events == ["connect", "disconnect"]


def test_runtime_data_paths_are_anchored_to_the_repo_root() -> None:
    """A-01: started from another cwd, relative paths missed `data/live_STOP` and
    began with an empty ledger. Every runtime path must be absolute, under the repo."""
    import runpy
    from types import SimpleNamespace

    import news_signal_poller

    # A fresh execution: the imported module's paths are redirected by tests/conftest.py.
    p = SimpleNamespace(**runpy.run_path(str(news_signal_poller.__file__), run_name="fresh"))
    repo = Path(news_signal_poller.__file__).resolve().parents[1]
    assert repo == p.REPO_ROOT
    assert p.KILL_SWITCH_PATH.is_absolute()
    assert p.KILL_SWITCH_PATH.parts[-2:] == ("data", "live_STOP")
    expected = {
        "KILL_SWITCH_PATH": repo / "data" / "live_STOP",
        "PAPER_KILL_SWITCH_PATH": repo / "data" / "paper_STOP",
        "LEDGER_DIR": repo / "data" / "auto_trader",
        "PAPER_LEDGER_DIR": repo / "data" / "auto_trader_paper",
        "JUDGMENT_DIR": repo / "data" / "news_judgments",
        "JUDGMENT_DIR_PAPER": repo / "data" / "news_judgments_paper",
        "DETAIL_ARCHIVE_DIR": repo / "data" / "toss_detail",
        "POLLER_LOCK_PATH": repo / "data" / "auto_trader" / "poller.lock",
        "PAPER_POLLER_LOCK_PATH": repo / "data" / "auto_trader_paper" / "poller.lock",
        "DART_DB_PATH": repo.parent / "scalp-it" / "data" / "dart.db",
    }
    for name, path in expected.items():
        assert getattr(p, name) == path, name
        assert getattr(p, name).is_absolute(), name


def test_one_failing_article_does_not_drop_the_batch_or_its_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A-03: an exception from one article (e.g. a non-JSON detail body) used to escape
    the poll loop, kill `_run_locked` and lose the batch's pending entries. It also
    checks the order path's `tools` globals are pinned to the poller's absolute paths."""
    import asyncio
    from types import SimpleNamespace

    import news_signal_poller

    from daytrade_it.interfaces.mcp import tools

    class _Engine:
        async def dispose(self) -> None: ...

    class _Broker:
        def __init__(self, api: object) -> None: ...

        def connect(self) -> bool:
            return True

        def disconnect(self) -> None: ...

    closed: list[str] = []

    class _KrQuant:
        def __init__(self, *a: object, **kw: object) -> None: ...

        def get_stock_master(self) -> dict:
            return {}

        def get_adjusted_daily_bars(self, *a: object, **kw: object) -> list:
            return [SimpleNamespace(date=dt.date.today() - dt.timedelta(days=1))]

        def get_regular_session_close(self, *a: object, **kw: object) -> None:
            return None

        def close(self) -> None:
            closed.append("kr_quant")

    class _Clients:
        poll_interval = 60

        async def __aenter__(self) -> "_Clients":
            return self

        async def __aexit__(self, *_: object) -> None: ...

        async def poll_once(self) -> list:
            return [SimpleNamespace(id="bad"), SimpleNamespace(id="good")]

    class _Trader:
        def __init__(self, *a: object, **kw: object) -> None: ...

        def manage(self) -> None: ...

        last_held: frozenset[str] = frozenset()

    processed: list[str] = []

    async def fake_process_article(
        article: SimpleNamespace, *a: object, pending: list, **kw: object
    ) -> None:
        if article.id == "bad":
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        processed.append(article.id)
        pending.append(article.id)

    entered: list[list] = []

    async def fake_enter_batch(trader: object, pending: list) -> None:
        entered.append(list(pending))

    monkeypatch.setenv("GPTQ_DATABASE_URL", "postgresql://x/y")  # pragma: allowlist secret
    monkeypatch.setenv("KIWOOM_APP_KEY", "k")
    monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
    monkeypatch.setattr(
        news_signal_poller, "DatabaseManager", lambda **_kw: SimpleNamespace(engine=_Engine())
    )
    monkeypatch.setattr(news_signal_poller, "KiwoomAPI", lambda **_kw: object())
    monkeypatch.setattr(news_signal_poller, "KiwoomBroker", _Broker)
    monkeypatch.setattr(news_signal_poller, "QuantAirflowDBClient", _KrQuant)
    monkeypatch.setattr(news_signal_poller, "AnthropicClient", _Clients)
    monkeypatch.setattr(news_signal_poller, "TossNewsClient", _Clients)
    monkeypatch.setattr(news_signal_poller, "AutoTrader", _Trader)
    monkeypatch.setattr(news_signal_poller, "process_article", fake_process_article)
    monkeypatch.setattr(news_signal_poller, "enter_batch", fake_enter_batch)
    monkeypatch.setattr(news_signal_poller, "_sweep_tick_pins", lambda: None)
    monkeypatch.setattr(news_signal_poller, "KILL_SWITCH_PATH", tmp_path / "live_STOP")
    monkeypatch.setattr(news_signal_poller, "JUDGMENT_DIR", tmp_path / "judgments")
    log = _RecordingLogger()
    monkeypatch.setattr(news_signal_poller, "logger", log)

    asyncio.run(
        news_signal_poller._run_locked(
            once=True,
            stop_at=dt.time(15, 20),
            execute=True,
            confirm_real=False,
            exits_until=dt.time(15, 30),
            paper=False,
        )
    )

    assert processed == ["good"]
    assert closed == ["kr_quant"]  # A-14
    assert entered == [["good"]]
    [failed] = [kw for _lvl, ev, kw in log.records if ev == "news_signal_poller: article failed"]
    assert failed == {"article_id": "bad"}
    assert tmp_path / "live_STOP" == tools._KILL_SWITCH_PATH
    assert tools._DART_DB_PATH == news_signal_poller.DART_DB_PATH


@pytest.mark.parametrize("unseen", [False, True])
async def test_article_detail_is_fetched_only_when_a_pair_is_unseen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, unseen: bool
) -> None:
    """#26: a restart re-polls judged articles; if every known pair is already in today's
    judgment log, `process_pair` would skip them all -- so the body is not fetched or
    archived again. One unseen pair keeps the old path."""
    import news_signal_poller
    from news_signal_poller import judgment_key, process_article

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.brokers.base import KST
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    fetched: list[str] = []

    async def fake_fetch(scraper: object, url: str) -> dict:
        fetched.append(url)
        return {"body": "full"}

    paired: list[tuple[str, str | None]] = []

    async def fake_pair(article, ticker, stock, **kw):  # noqa: ANN001, ANN202
        paired.append((ticker.value, kw["full_body_text"]))

    monkeypatch.setattr(news_signal_poller, "fetch_article_detail", fake_fetch)
    monkeypatch.setattr(news_signal_poller, "extract_full_body", lambda detail: detail["body"])
    monkeypatch.setattr(news_signal_poller, "process_pair", fake_pair)
    monkeypatch.setattr(news_signal_poller, "DETAIL_ARCHIVE_DIR", tmp_path / "toss_detail")

    a, b = Ticker(value="005930"), Ticker(value="000660")
    article = NewsArticle(
        title="삼성전자·SK하이닉스 공급계약",
        content="본문",
        source="toss",
        url="https://example.com/a",
        published_at=dt.datetime.now(KST),
        tickers=[a, b, Ticker(value="999999")],  # 999999: not in the stock master
    )
    stocks = {
        "005930": StockInfo(code="005930", name="삼성전자", market="KOSPI"),
        "000660": StockInfo(code="000660", name="SK하이닉스", market="KOSPI"),
    }
    judgments = JudgmentLog(tmp_path / "judgments", dt.datetime.now(KST).date())
    judgments.append(judgment_key(article, a), {"v2": None, "v4_shadow": None})
    if not unseen:
        judgments.append(judgment_key(article, b), {"v2": None, "v4_shadow": None})

    await process_article(
        article,
        stocks,
        dt.datetime.now(KST) - dt.timedelta(hours=1),
        dt.datetime.now(KST) + dt.timedelta(hours=1),
        toss_detail=object(),
        judgments=judgments,
    )

    archived = sorted((tmp_path / "toss_detail").rglob("*.json"))
    if unseen:
        assert fetched == ["https://example.com/a"]
        assert [p.name for p in archived] == [f"{article.id}.json"]
        assert paired == [("005930", "full"), ("000660", "full")]
    else:
        assert fetched == []
        assert archived == []
        assert paired == []


def test_tick_pins_are_replaced_whole_never_rewritten_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A-13: scalp-it reads the file every 60 s; an in-place rewrite can be read while empty."""
    import news_signal_poller

    path = tmp_path / "collect_pins_extra.txt"
    path.write_text("# old\n000660\n", encoding="utf-8")
    monkeypatch.setattr(news_signal_poller, "TICK_PIN_PATH", path)
    monkeypatch.setattr(news_signal_poller, "_pinned_codes", {"005930": dt.datetime.max})

    with path.open(encoding="utf-8") as reader:  # opened before the write, read after it
        news_signal_poller._write_tick_pins(dt.date(2026, 12, 24))
        assert reader.read() == "# old\n000660\n"
    assert path.read_text(encoding="utf-8").splitlines()[1:] == ["005930"]
    assert [p.name for p in tmp_path.glob("*pins*")] == [path.name]  # no temporary file left


def test_the_suite_never_points_at_the_real_pin_file() -> None:
    """The 08:45 preopen runs this suite; it used to overwrite scalp-it's live pin file."""
    import news_signal_poller
    import scripts.news_signal_poller as packaged

    for module in (news_signal_poller, packaged):
        assert "scalp-it" not in module.TICK_PIN_PATH.parts


class _LoopEnded(BaseException):
    """Leaves the endless poll loop from a fake; not an Exception, so nothing swallows it."""


class _LoopHarness:
    """Runs the real `_run_locked` with fake clients and records what it builds and calls."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ticks: int) -> None:
        from types import SimpleNamespace

        import news_signal_poller as p

        harness = self
        self.trader_args: tuple | None = None
        self.managed = 0
        self.polls = 0

        class _Engine:
            async def dispose(self) -> None: ...

        class _Broker:
            def __init__(self, api: object) -> None: ...

            def connect(self) -> bool:
                return True

            def disconnect(self) -> None: ...

        class _KrQuant:
            def __init__(self, *a: object, **kw: object) -> None: ...

            def get_stock_master(self) -> dict:
                return {}

            def get_adjusted_daily_bars(self, *a: object, **kw: object) -> list:
                return [SimpleNamespace(date=dt.date.today() - dt.timedelta(days=1))]

            def get_regular_session_close(self, *a: object, **kw: object) -> None:
                return None

            def close(self) -> None: ...

        class _Clients:
            poll_interval = 0

            async def __aenter__(self) -> "_Clients":
                return self

            async def __aexit__(self, *_: object) -> None: ...

            async def poll_once(self) -> list:
                harness.polls += 1
                return []

        class _Trader:
            def __init__(self, broker: object, ledger_dir: Path, *, live: bool) -> None:
                harness.trader_args = (type(broker).__name__, ledger_dir, live)

            def manage(self) -> None:
                harness.managed += 1
                if harness.managed > ticks:
                    raise _LoopEnded

            last_held: frozenset[str] = frozenset()

            def report_leftovers(self) -> None: ...

        async def no_sleep(_seconds: float) -> None: ...

        self.broker_name = _Broker.__name__
        monkeypatch.setenv("GPTQ_DATABASE_URL", "postgresql://x/y")  # pragma: allowlist secret
        monkeypatch.setenv("KIWOOM_APP_KEY", "k")
        monkeypatch.setenv("KIWOOM_APP_SECRET", "s")
        for name, value in {
            "DatabaseManager": lambda **_kw: SimpleNamespace(engine=_Engine()),
            "KiwoomAPI": lambda **_kw: object(),
            "KiwoomBroker": _Broker,
            "QuantAirflowDBClient": _KrQuant,
            "AnthropicClient": _Clients,
            "TossNewsClient": _Clients,
            "AutoTrader": _Trader,
            "JUDGMENT_DIR": tmp_path / "judgments",
            "JUDGMENT_DIR_PAPER": tmp_path / "judgments_paper",
            "logger": _RecordingLogger(),
        }.items():
            monkeypatch.setattr(p, name, value)
        monkeypatch.setattr(p.asyncio, "sleep", no_sleep)

    def run(self, *, execute: bool, confirm_real: bool, paper: bool) -> None:
        import asyncio

        import news_signal_poller

        with pytest.raises(_LoopEnded):
            asyncio.run(
                news_signal_poller._run_locked(
                    once=False,
                    stop_at=dt.time.max,
                    execute=execute,
                    confirm_real=confirm_real,
                    exits_until=dt.time.max,
                    paper=paper,
                )
            )


@pytest.mark.parametrize("mode", ["dry_run", "live", "paper"])
def test_each_mode_builds_its_own_broker_ledger_and_kill_switch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """--paper must never hand the real broker to the trader; --execute alone must not order."""
    import news_signal_poller as p

    from daytrade_it.interfaces.mcp import tools

    harness = _LoopHarness(monkeypatch, tmp_path, ticks=1)
    harness.run(execute=True, confirm_real=mode == "live", paper=mode == "paper")

    real = harness.broker_name
    assert (*harness.trader_args, tools._KILL_SWITCH_PATH) == {
        "dry_run": (real, p.LEDGER_DIR, False, p.KILL_SWITCH_PATH),
        "live": (real, p.LEDGER_DIR, True, p.KILL_SWITCH_PATH),
        "paper": ("CorePaperBroker", p.PAPER_LEDGER_DIR, True, p.PAPER_KILL_SWITCH_PATH),
    }[mode]


@pytest.mark.parametrize("paper", [False, True])
def test_kill_switch_stops_polling_but_exits_stay_managed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, paper: bool
) -> None:
    """Each mode obeys only its own stop file, and the loop keeps managing exits under it."""
    import news_signal_poller as p

    own, other = p.KILL_SWITCH_PATH, p.PAPER_KILL_SWITCH_PATH
    if paper:
        own, other = other, own

    own.touch()
    stopped = _LoopHarness(monkeypatch, tmp_path, ticks=3)
    stopped.run(execute=True, confirm_real=False, paper=paper)
    assert (stopped.managed, stopped.polls) == (4, 0)

    own.unlink()
    other.touch()
    running = _LoopHarness(monkeypatch, tmp_path, ticks=3)
    running.run(execute=True, confirm_real=False, paper=paper)
    assert running.polls == 3


async def _judge_pairs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    reply: Callable[[httpx.Request], httpx.Response],
    *,
    pairs: int,
    same_article: bool,
) -> None:
    """Judge `pairs` pairs through the real client; only its HTTP transport is fake."""
    from uuid import uuid4

    import news_signal_poller as p

    from daytrade_it.domain.entities.news import NewsArticle
    from daytrade_it.domain.value_objects import Ticker
    from daytrade_it.infrastructure.external.anthropic_client import AnthropicClient
    from daytrade_it.infrastructure.external.quant_airflow_db_client import StockInfo

    monkeypatch.setattr(p, "_scoring_failures", 0)
    monkeypatch.setattr(p, "_schema_failed_article", None)

    async def no_sleep(_seconds: float) -> None: ...

    claude = AnthropicClient(api_key="test-key", sleep=no_sleep)
    await claude.close()
    claude._client = httpx.AsyncClient(transport=httpx.MockTransport(reply))

    tickers = [Ticker(value=f"{n:06d}") for n in range(1, pairs + 1)]
    shared = uuid4()
    async with claude:
        for ticker in tickers:
            article = NewsArticle(
                id=shared if same_article else uuid4(),
                title="공급계약",
                content="본문",
                source="toss",
                url="https://example.invalid/1",
                published_at=dt.datetime.now(dt.UTC),
                tickers=tickers if same_article else [ticker],
            )
            await p.process_pair(
                article,
                ticker,
                StockInfo(code=ticker.value, name=ticker.value),
                claude=claude,
                broker=object(),
                db_client=object(),
                gen=object(),
                db=object(),
                expires_at=dt.datetime.now(dt.UTC),
                trader=None,
                judgments=JudgmentLog(tmp_path, dt.date(2026, 9, 17)),
                full_body_text=None,
                paper_seen=set(),
            )


@pytest.mark.parametrize("text", ["I cannot answer that.", '{"subject": "headline"}'])
@pytest.mark.parametrize("same_article", [True, False])
async def test_one_article_cannot_stop_trading_with_unparseable_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, same_article: bool, text: str
) -> None:
    """A headline that talks the model out of the schema fails every ticker tagged on it.

    Uses the real client: a stub raising `SchemaError` hid that `score_article` never
    lets that type out, so the once-per-article rule did not run in production.
    """
    import news_signal_poller as p

    def reply(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})

    pairs = p.SCORING_FAILURE_LIMIT + 1
    await _judge_pairs(tmp_path, monkeypatch, reply, pairs=pairs, same_article=same_article)
    assert p._scoring_failures == (1 if same_article else pairs)
    assert p.PAPER_KILL_SWITCH_PATH.exists() is not same_article


@pytest.mark.parametrize("failure", [401, 429, 500, 529, "network", "timeout", "not json"])
async def test_api_outage_on_one_article_still_stops_trading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: int | str
) -> None:
    """An outage is not the article's fault: every pair counts, even within one article."""
    import news_signal_poller as p

    def reply(request: httpx.Request) -> httpx.Response:
        if failure == "network":
            raise httpx.ConnectError("refused", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if failure == "not json":
            return httpx.Response(200, content=b"<html>gateway</html>")
        return httpx.Response(int(failure), json={"type": "error"})

    limit = p.SCORING_FAILURE_LIMIT
    await _judge_pairs(tmp_path, monkeypatch, reply, pairs=limit - 1, same_article=True)
    assert p._scoring_failures == limit - 1
    assert not p.PAPER_KILL_SWITCH_PATH.exists()

    await _judge_pairs(tmp_path, monkeypatch, reply, pairs=limit, same_article=True)
    assert p._scoring_failures == limit
    assert p.PAPER_KILL_SWITCH_PATH.exists()


def test_replay_repeats_the_live_session_times_and_cap() -> None:
    """The copies are deliberate: a past day keeps the rule it traded under.

    A live value that changes fails here. Give the replay a dated value for the days
    before the change (as `REGULAR_CLOSE_FROM` does), then update this test.
    """
    import news_signal_poller as poller

    from daytrade_it.application.replay import day_replay, events
    from daytrade_it.application.signals import entry_filter
    from daytrade_it.application.trading.auto_trader import TradingLimits

    first_poll = TradingLimits().entry_start
    assert poller.FIRST_POLL == day_replay.FIRST_POLL == events.FIRST_POLL == first_poll
    assert poller.SESSION_CLOSE == day_replay.SESSION_CLOSE
    assert entry_filter.MAX_PRE_ENTRY_MOVE == day_replay.DEFAULT_MAX_PRE_ENTRY_MOVE
