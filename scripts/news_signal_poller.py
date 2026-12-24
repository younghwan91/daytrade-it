"""Live news→signal daemon.

Polls Toss's live news dashboard and, for every (article, tagged company)
pair, scores it with Claude (`infrastructure/external/anthropic_client.py`,
prompt v2). A bullish main/partial-subject pair whose stock is not already
up > 3% vs. the prior regular-session close (`application/signals/entry_filter.py`) becomes
a COMPOSITE BUY signal in `gptquant.trading_signals`, expiring at that
session's close, for `execute_trade(signal_id=...)` to pick up.

Every rule here was measured against real same-session outcomes before
being adopted -- see docs/research/2026-09-13-news-prompt-eval.md.
Articles published before the previous session's close are skipped (the
eval only labeled first-session reactions), and nothing is polled before
09:00:30 KST (the eval entered pre-market news at the opening price).

With `--execute`, persisted signals go to `AutoTrader` (1 share, flat by
the close); orders are real only with `--confirm-real` as well.

Every judged pair (not only signals) is appended to
`data/news_judgments/YYYY-MM-DD.jsonl`, together with a shadow judgment
from prompt v4 (full article body, fetched from Toss's detail endpoint and
archived under `data/toss_detail/`). v4 never affects signals; it is there
for a forward comparison with v2.

Usage:
    uv run python scripts/news_signal_poller.py                          # signals only
    uv run python scripts/news_signal_poller.py --execute                # + dry-run trading
    uv run python scripts/news_signal_poller.py --execute --confirm-real # + REAL orders
    uv run python scripts/news_signal_poller.py --once                   # single poll
    uv run python scripts/news_signal_poller.py --execute --paper        # + PAPER orders

Paper mode (`--execute --paper`, never with `--confirm-real`): quotes and
minute bars still come from the real Kiwoom API (read-only), but orders go
to `CorePaperBroker` -- krx-quant-core's `PaperBroker`, filled against those
real quotes -- and AutoTrader writes its ledger to `data/auto_trader_paper/`,
never `data/auto_trader/`. Paper cash starts at 10,000,000 KRW. Pairs are
judged exactly as in live mode (same prefilter, same Claude calls), but
nothing is shared with live dedup state: judgments go to
`data/news_judgments_paper/` and signals are NOT persisted to the gptquant DB
(dedup by (article, ticker) is in memory, plus the paper judgment log across
restarts). `news_signal_daemon.sh` runs this mode.

Single instance per mode: `run()` holds `<repo>/data/auto_trader/poller.lock`
(live/dry-run) or `<repo>/data/auto_trader_paper/poller.lock` (`--paper`)
(krx-quant-core `InstanceLock`, anchored to the repo root, not the cwd) for its
whole life; a second poller of the same mode logs an ERROR with the holder pid
and returns (exit 0) before building any client. Paper and live never block
each other. `news_signal_daemon.sh` keeps its own flock too.

⚠️ 장중 trader 에서 live poller(`--paper` 없이)를 손으로 띄우지 말 것 — 실데몬이
하루 종일 쉰다. (A hand-started non-paper poller holds the live lock: the cron
daemon's restarts all exit on it and live trading, exits included, idles for the
rest of the day.) `--paper` uses its own lock and is independent of the live
daemon, but it still calls Claude for every judged pair -- it spends the same
Anthropic credits the live daemon needs.

Kill switch `data/live_STOP`: stops new signals and entries; exits keep
being managed until the close.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import sys
import typing
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kiwoom_client import KiwoomAPI
from krx_quant_core.execution.oms import AlreadyRunning, InstanceLock
from sqlalchemy import select

from daytrade_it.application.news.judgment_schema import (
    JudgedRow,
    JudgmentRecord,
    PrefilterSkippedRow,
)
from daytrade_it.application.news.mention_prefilter import skip_reason
from daytrade_it.application.signals.entry_filter import REGULAR_CLOSE_FROM
from daytrade_it.application.signals.news_entry import build_entry_candidate
from daytrade_it.application.trading.auto_trader import AutoTrader, rank_batch
from daytrade_it.domain.entities.news import NewsArticle
from daytrade_it.domain.services.signal_generator import SignalConfig, SignalGenerator
from daytrade_it.domain.value_objects import Ticker
from daytrade_it.infrastructure.brokers.base import KST, BrokerInterface
from daytrade_it.infrastructure.brokers.kiwoom_broker import KiwoomBroker
from daytrade_it.infrastructure.external.anthropic_client import (
    AnthropicClient,
    ArticleFeatures,
    SchemaError,
)
from daytrade_it.infrastructure.external.quant_airflow_db_client import (
    QuantAirflowDBClient,
    StockInfo,
)
from daytrade_it.infrastructure.external.toss_news_client import (
    TossNewsClient,
    detail_scraper,
    extract_full_body,
    fetch_article_detail,
)
from daytrade_it.infrastructure.persistence.database import DatabaseManager
from daytrade_it.infrastructure.persistence.models import TradingSignalModel
from daytrade_it.infrastructure.persistence.unit_of_work import UnitOfWork
from daytrade_it.shared.config.runtime_env import GptqDatabaseEnv, KiwoomEnv, NewsShadowEnv
from daytrade_it.shared.jsonl import append_jsonl_line, read_jsonl
from daytrade_it.shared.killswitch import stop_file_active
from daytrade_it.shared.logging import get_logger

logger = get_logger(__name__)

#: Every runtime path below is anchored to this checkout, not the cwd: started
#: from another directory, cwd-relative paths missed `data/live_STOP` and began
#: with an empty ledger. From the repo root (cron) they resolve to the same files.
REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"

KILL_SWITCH_PATH = DATA_DIR / "live_STOP"
#: Where `--paper` writes the consecutive-scoring-failure stop instead -- paper
#: mode must never write the live kill file (it would block tomorrow's entries).
PAPER_KILL_SWITCH_PATH = DATA_DIR / "paper_STOP"
#: scalp-it's OpenDART cache next to this checkout; pinned into `tools._DART_DB_PATH`
#: (whose default is cwd-relative) by `_run_locked`.
DART_DB_PATH = REPO_ROOT.parent / "scalp-it" / "data" / "dart.db"
DEFAULT_STOP_TIME = dt.time(15, 20)  # KST -- news polling stops here
#: With --execute, the process keeps managing exits until the closing auction
#: ends (KRX continuous trading ends 15:20; the auction runs to 15:30).
EXITS_UNTIL = dt.time(15, 30)
SESSION_CLOSE = dt.time(15, 20)  # signals expire here; day trades are flat by the close
FIRST_POLL = dt.time(9, 0, 30)
MANAGE_TICK_SECONDS = 30
LEDGER_DIR = DATA_DIR / "auto_trader"
PAPER_LEDGER_DIR = DATA_DIR / "auto_trader_paper"
JUDGMENT_DIR_PAPER = DATA_DIR / "news_judgments_paper"
#: Anchored to the repo root (not the cwd) so a poller started by hand from
#: another directory still collides with the cron daemon's lock.
POLLER_LOCK_PATH = LEDGER_DIR / "poller.lock"
#: `--paper` shares no state with live (own ledger/judgments, no DB writes,
#: paper_STOP), so it takes its own lock -- a paper run never idles the live daemon.
PAPER_POLLER_LOCK_PATH = PAPER_LEDGER_DIR / "poller.lock"
JUDGMENT_DIR = DATA_DIR / "news_judgments"
DETAIL_ARCHIVE_DIR = DATA_DIR / "toss_detail"
#: Liquid ticker (Samsung Electronics) whose bars stand in for "the market traded that day"
#: at startup: the previous trading day and the prior session's regular minute bars.
SESSION_PROBE_CODE = "005930"
#: Calendar days searched back for that previous session (covers long holidays).
PRIOR_SESSION_LOOKBACK_DAYS = 14


def kill_switch_active() -> bool:
    """Whether the live kill switch `data/live_STOP` is active.

    Returns:
        True when new signals and entries must stop.
    """
    return stop_file_active(KILL_SWITCH_PATH)


#: scalp-it 수집기가 60 초마다 다시 읽는 핀 목록. 저장 전용이라 그쪽 매매 판단이나
#: 주문 화이트리스트에는 닿지 않고(그쪽 테스트로 고정), 파일이 없거나 깨져도
#: 그쪽은 경고만 찍고 지나간다. 우리 쪽 실패도 매매를 막아서는 안 되므로 모든
#: 예외를 삼킨다 -- 체결 데이터 수집은 있으면 좋은 것이지 매매의 전제가 아니다.
TICK_PIN_PATH = Path.home() / "git" / "scalp-it" / "data" / "collect_pins_extra.txt"

#: 후보를 핀해 두는 시간. 호가·체결은 "도착 시점의 체결 흐름이 그 뒤 움직임을
#: 알려주는가"를 보려고 받는다 -- 분 단위 미시구조 질문이다. 며칠짜리 흐름은
#: 분봉으로 충분하고 그건 전 종목 이미 있다. 우리는 기사보다 중앙값 22 분 늦게
#: 도착하므로 폭등의 **시작**은 못 본다. 볼 수 있는 건 "이미 시작된 것이 계속
#: 가는가"이고, 60 분이면 그 판단 재료(도착 시점 흐름 + 그 뒤 실제 움직임)가
#: 다 들어온다. 실측 동시 수요: 30 분 13~14 종목, 60 분 19~24, 120 분 33~39.
TICK_PIN_TTL = dt.timedelta(minutes=60)

#: 보유 종목은 종가까지 둔다 -- 청산 판단은 이미 구독이 warm-up 된 상태라
#: 미시구조를 실제로 쓸 수 있는 유일한 자리다.
TICK_PIN_HELD_UNTIL = dt.time(15, 30)

#: 장전 판정 전원을 핀하는 마감 시각. 개장 후 첫 5분은 08:xx 기사의 판정이
#: 아직 끝나는 중이라 09:00 이 아니라 09:05 다 (실측: 장전 판정 12~23 종목/일).
PRE_MARKET_PIN_UNTIL = dt.time(9, 5)

#: 안전 상한. 키움 동시 구독 100 을 scalp-it 실매매와 나눠 쓰므로 혼자 다
#: 먹지 않는다. TTL 이 먼저 걸려 보통 여기까지 오지 않는다.
TICK_PIN_MAX = 30

#: code -> 만료 시각. 순서와 만료를 같이 들고 있어야 해서 dict 다(3.7+ 삽입 순서 유지).
_pinned_codes: dict[str, dt.datetime] = {}
_pin_day: dt.date | None = None


def _write_tick_pins(day: dt.date) -> None:
    """핀 목록 파일을 통째로 바꿔 넣는다. scalp-it 이 없는 호스트에서는 아무것도 하지 않는다.

    수집기가 60초마다 읽으므로 제자리에 쓰지 않는다 -- 비우고 쓰는 사이에 읽으면 핀이 전부
    풀린 것으로 보인다(A-13).

    Args:
        day: Date written in the header line.
    """
    if not TICK_PIN_PATH.parent.is_dir():
        return
    tmp = TICK_PIN_PATH.with_name(TICK_PIN_PATH.name + ".tmp")
    tmp.write_text(
        f"# daytrade-it {day.isoformat()} 매수 판정 종목 "
        f"(TTL {int(TICK_PIN_TTL.total_seconds() // 60)}분, 보유분은 종가까지)\n"
        + "".join(f"{c}\n" for c in _pinned_codes),
        encoding="utf-8",
    )
    tmp.replace(TICK_PIN_PATH)


def _pin_for_tick_collection(code: str, *, held: bool = False) -> None:
    """매수 판정이 난 종목을 수집기 핀 목록에 넣고, 시간이 지나면 뺀다.

    **덧붙이기만 하면 스스로를 막는다.** 키움 실시간 구독은 동시 100 종목이
    상한이고 그 자리를 scalp-it 실매매와 나눠 쓴다. 09-17 에 70 개를 핀했더니
    09-18 에는 그 70 개가 자리를 잡고 있어 새 뉴스 종목이 못 들어갔다 --
    판정 이후 호가 커버리지가 31% -> 23% 로 떨어졌다. 어제 관심 종목이 오늘
    관심 종목을 막는 구조였다.

    개수가 아니라 **시간**으로 자른다. 뉴스는 하루 종일 흩어져 들어오므로,
    각 종목을 `TICK_PIN_TTL` 만 잡고 놓으면 동시 수요가 70 이 아니라 19~24 로
    떨어진다. 개수 상한만 두면 뉴스가 몰릴 때 10 분 만에 밀려나고 뜸할 때는
    세 시간을 들고 있어, 필요한 창과 어긋난다.

    `held=True`(실제로 담은 종목)는 종가까지 둔다 -- 청산 판단은 구독이 이미
    warm-up 된 상태라 미시구조를 실제로 쓸 수 있는 유일한 자리다.

    Write failures are logged and swallowed: tick collection must never block trading.

    Args:
        code: Six-digit KRX code to pin.
        held: True for a position the trader holds; it stays pinned until 15:30 KST.
    """
    global _pin_day
    now = dt.datetime.now(KST)
    if _pin_day != now.date():
        _pin_day = now.date()
        _pinned_codes.clear()

    close = dt.datetime.combine(now.date(), TICK_PIN_HELD_UNTIL, tzinfo=KST)
    expiry = close if held else min(now + TICK_PIN_TTL, close)
    # 보유로 승격되면 만료를 늘리기만 한다(후보로 먼저 핀돼 있어도 안 줄어든다).
    if expiry <= _pinned_codes.get(code, now):
        return
    _pinned_codes[code] = expiry

    live = {c: e for c, e in _pinned_codes.items() if e > now}
    if len(live) > TICK_PIN_MAX:  # 안전 상한 -- 만료가 이른 것부터 버린다
        live = dict(sorted(live.items(), key=lambda kv: kv[1])[-TICK_PIN_MAX:])
    _pinned_codes.clear()
    _pinned_codes.update(live)

    try:
        _write_tick_pins(now.date())
    except Exception:  # noqa: BLE001 -- 수집 실패가 매매를 멈춰서는 안 된다
        logger.warning("news_signal_poller: tick pin write failed", code=code)


def _sweep_tick_pins() -> None:
    """만료된 핀을 걷어낸다. 주기적으로 불러야 한다.

    핀은 새 매수 판정이 날 때만 다시 쓰이므로, 한 시간 동안 판정이 없으면
    만료된 종목이 파일에 남아 자리를 계속 먹는다 -- 날짜 초기화를 안 했을 때와
    같은 결함의 작은 판이다. 루프에서 불러 시간이 지나면 실제로 빠지게 한다.
    """
    now = dt.datetime.now(KST)
    live = {c: e for c, e in _pinned_codes.items() if e > now}
    if len(live) == len(_pinned_codes):
        return
    _pinned_codes.clear()
    _pinned_codes.update(live)
    try:
        _write_tick_pins(now.date())
    except Exception:  # noqa: BLE001
        logger.warning("news_signal_poller: tick pin sweep failed")


#: v4 그림자 판정(본문 전체). 기본 꺼짐 -- 백테스트가 본문을 못 구해 운영과
#: 조건이 달라지므로 쓸 수 없다고 결론이 났다. 켜면 판정 비용이 두 배가 된다.
#: Read once at import, as before (`NewsShadowEnv` keeps the old truthy set).
V4_SHADOW_ENABLED = NewsShadowEnv().v4_shadow

#: 판정 연속 실패가 이만큼 쌓이면 신규 진입을 자동으로 멈춘다. 한 번의 일시적
#: 오류로 하루를 날리지 않을 만큼 크고, 크레딧 소진·키 만료처럼 계속되는 고장을
#: 장 초반에 잡을 만큼 작은 값.
SCORING_FAILURE_LIMIT = 10

_scoring_failures = 0

#: 마지막으로 형식 오류(`SchemaError`)를 낸 기사. 한 기사는 최대 11쌍을 판정하므로, 모델이 JSON 을
#: 안 내게 만드는 기사 하나가 쌍마다 세어져 혼자 한도를 채울 수 있었다. 기사당 한 번만 센다.
_schema_failed_article: UUID | None = None


class JudgmentLog:
    """Every (article, ticker) judgment, one JSONL per day.

    Kept for all pairs -- not just the ones that became signals -- so a
    later forward evaluation of v2 vs shadow v4 isn't biased toward what the
    live rule selected. Also dedups re-judging after a restart.
    """

    def __init__(self, directory: Path, day: dt.date) -> None:
        """Open the day's log and load the keys already judged.

        A line that cannot be read (truncated by a crash, invalid JSON, no ``key``) is
        skipped with a warning instead of stopping the poller (#19); its pair is simply
        judged again and logged anew.

        Args:
            directory: Judgment log directory.
            day: Trading day (file `<directory>/<YYYY-MM-DD>.jsonl`).
        """
        self._path = directory / f"{day.isoformat()}.jsonl"
        self._keys: set[str] = set()
        if self._path.exists():
            for row in read_jsonl(self._path, required_keys=("key",)).rows:
                self._keys.add(row["key"])

    def seen(self, key: str) -> bool:
        """Whether a pair was already logged today.

        Args:
            key: Pair key `<article id>|<ticker>`.

        Returns:
            True if the key is in today's log.
        """
        return key in self._keys

    def append(self, key: str, record: JudgmentRecord) -> None:
        """Append one judgment row and mark its key seen.

        A truncated last line is ended first so the new row stays on its own line.

        Args:
            key: Pair key `<article id>|<ticker>`.
            record: Row fields after ``key`` (``judgment_schema``; serialised with
                ``default=str``).
        """
        self._path.parent.mkdir(parents=True, exist_ok=True)
        append_jsonl_line(
            self._path, json.dumps({"key": key, **record}, ensure_ascii=False, default=str)
        )
        self._keys.add(key)


def judgment_key(article: NewsArticle, ticker: Ticker) -> str:
    """Pair key `<article id>|<ticker>` used by `JudgmentLog`.

    Args:
        article: The polled article.
        ticker: One tagged company of the article.

    Returns:
        The pair key.
    """
    return f"{article.id}|{ticker.value}"


def session_close_kst(day: dt.date) -> dt.datetime:
    """Signal expiry for a session: `SESSION_CLOSE` (15:20) KST on `day`.

    Args:
        day: Session date.

    Returns:
        Timezone-aware KST datetime.
    """
    return dt.datetime.combine(day, SESSION_CLOSE, tzinfo=KST)


async def process_pair(
    article: NewsArticle,
    ticker: Ticker,
    stock: StockInfo,
    claude: AnthropicClient,
    broker: BrokerInterface,
    db_client: QuantAirflowDBClient,
    gen: SignalGenerator,
    db: DatabaseManager,
    expires_at: dt.datetime,
    trader: AutoTrader | None,
    judgments: JudgmentLog,
    full_body_text: str | None,
    pending: list | None = None,
    paper_seen: set[str] | None = None,
) -> None:
    """Judge one (article, company) pair; persist a BUY signal if one emerges.

    Every failure is caught and logged, never raised -- one bad pair must
    not stop the loop or the other pairs in the batch.

    `paper_seen` (paper mode only): dedup in this set instead of the signal DB,
    and never persist -- live's dedup state must not see paper signals.

    Args:
        article: The polled article.
        ticker: The tagged company of the pair.
        stock: Stock master row for ``ticker``.
        claude: News judge client.
        broker: Broker used by the no-chase filter.
        db_client: kr_quant client used by the no-chase filter.
        gen: Signal generator.
        db: gptquant database for signal dedup and persistence (unused in paper mode).
        expires_at: Signal expiry (today's session close).
        trader: Auto trader, or None when not executing.
        judgments: Today's judgment log.
        full_body_text: Full article body for the v4 shadow judgment, if fetched.
        pending: If given, BUYs are appended as ``(signal, surprise, score)`` for
            ``enter_batch`` instead of being entered at once.
        paper_seen: Paper-mode in-memory dedup set; None in live mode.
    """
    pair_key = judgment_key(article, ticker)
    if judgments.seen(pair_key):
        return

    # 판정 전에 버릴 쌍은 버린다 -- 시황 묶음·표·지수 해설은 97,721 건에서 매수
    # 후보가 거의 나오지 않았다. 제목과 관련 종목 수만 보므로 백테스트와 같은
    # 판단을 한다(본문은 두 세계가 서로 다르다).
    reason = skip_reason(article.title, len(article.tickers))
    if reason is not None:
        logger.info(
            "news_signal_poller: prefilter skipped",
            ticker=ticker.value,
            name=stock.name,
            reason=reason,
            related_n=len(article.tickers),
            title=(article.title or "")[:80],
        )
        # 판정한 쌍과 같은 형식으로 남긴다 -- 이 아카이브를 재생하는 백테가
        # 운영이 실제로 판정한 풀을 그대로 보게.
        judgments.append(
            pair_key,
            PrefilterSkippedRow(
                article_id=str(article.id),
                ticker=ticker.value,
                name=stock.name,
                title=article.title,
                category=article.category,
                published_at=article.published_at.isoformat(),
                judged_at=dt.datetime.now(KST).isoformat(),
                full_body_chars=0,
                prefilter_skipped=True,
                prefilter_reason=reason,
                prefilter_tag=reason.split(":", 1)[1] if reason.startswith("roundup:") else None,
                v2=None,
                v4_shadow=None,
            ),
        )
        return

    # Dedup across restarts (TossNewsClient's seen-id cache is in-memory).
    if paper_seen is not None:
        if pair_key in paper_seen:
            return
    else:
        try:
            async with UnitOfWork(db) as uow:
                existing = await uow.session.execute(
                    select(TradingSignalModel.id).where(
                        TradingSignalModel.news_article_id == article.id,
                        TradingSignalModel.ticker == ticker.value,
                    )
                )
                if existing.first() is not None:
                    return
        except Exception:
            logger.exception("news_signal_poller: dedup lookup failed", article_id=str(article.id))
            return

    try:
        features = await claude.score_article(
            code=ticker.value,
            name=stock.name,
            market=stock.market,
            sector=stock.sector,
            title=article.title,
            body=article.summary or article.content,
            category=article.category,
        )
    except Exception as exc:
        global _schema_failed_article, _scoring_failures
        repeated = isinstance(exc, SchemaError) and article.id == _schema_failed_article
        if isinstance(exc, SchemaError):
            _schema_failed_article = article.id
        if not repeated:
            _scoring_failures += 1
        logger.exception(
            "news_signal_poller: scoring failed",
            article_id=str(article.id),
            ticker=ticker.value,
            consecutive=_scoring_failures,
        )
        stop_path = KILL_SWITCH_PATH if paper_seen is None else PAPER_KILL_SWITCH_PATH
        # `>=` 이고 파일이 없을 때만: 예전 `==` 는 프로세스당 한 번만 걸려, 사람이 정지
        # 파일을 지운 뒤 실패가 이어져도(카운터가 이미 한도를 넘어) 다시 멈추지 않았다(A-12).
        if _scoring_failures >= SCORING_FAILURE_LIMIT and not stop_path.exists():
            # 판정을 못 하면 뉴스 매매의 근거가 없다. 09-16 에는 크레딧이 떨어져
            # 09:07~14:58 동안 86 건이 실패했는데도 데몬이 조용히 계속 돌았고,
            # 아무도 장이 끝날 때까지 몰랐다. 신규 진입만 막고 청산은 계속 돈다.
            stop_path.parent.mkdir(parents=True, exist_ok=True)
            stop_path.write_text(
                f"{dt.datetime.now(KST).isoformat()} 판정 연속 실패 "
                f"{SCORING_FAILURE_LIMIT} 회로 신규 진입을 자동 중단한다.\n"
                f"마지막 오류: {type(exc).__name__}: {exc}\n"
                "원인을 고친 뒤 이 파일을 지우면 재개된다.\n",
                encoding="utf-8",
            )
            logger.critical(
                "news_signal_poller: 판정 연속 실패 -- 신규 진입 중단",
                consecutive=_scoring_failures,
                error=f"{type(exc).__name__}: {exc}",
            )
        return

    globals()["_scoring_failures"] = 0  # 연속 실패만 센다 -- 한 번 성공하면 초기화.

    sentiment = features.to_sentiment()
    logger.info(
        "news_signal_poller: judged",
        ticker=ticker.value,
        name=stock.name,
        subject=features.subject,
        score=round(sentiment.score, 3),
        label=sentiment.label.value,
        title=article.title[:80],
    )

    # v4 그림자(본문 전체)는 2026-09-20 부터 기본으로 끈다. 백테스트는 본문을
    # 구할 수 없어 운영과 조건이 달라지므로 v4 는 쓸 수 없다고 이미 결론이
    # 났는데, 하루 122 건씩 계속 호출하고 있었다 -- 판정 비용의 절반($0.23/일,
    # 월 $4.70)이 쓰지 않기로 한 것에 나가고 있었다.
    # 다시 켜려면 DAYTRADE_NEWS_V4_SHADOW=1.
    shadow: ArticleFeatures | None = None
    if full_body_text and V4_SHADOW_ENABLED:
        try:
            shadow = await claude.score_article(
                code=ticker.value,
                name=stock.name,
                market=stock.market,
                sector=stock.sector,
                title=article.title,
                body=full_body_text,
                category=article.category,
                full_body=True,
            )
        except Exception:
            logger.exception("news_signal_poller: shadow v4 scoring failed", ticker=ticker.value)

    judgments.append(
        pair_key,
        JudgedRow(
            article_id=str(article.id),
            ticker=ticker.value,
            name=stock.name,
            title=article.title,
            category=article.category,
            published_at=article.published_at.isoformat(),
            judged_at=dt.datetime.now(KST).isoformat(),
            full_body_chars=len(full_body_text or ""),
            v2={**asdict(features), "score": features.score()},
            v4_shadow={**asdict(shadow), "score": shadow.score()} if shadow else None,
        ),
    )
    # 장전 판정 종목은 매수 여부와 상관없이 수집기에 핀한다 (2026-10-05).
    # 매수 판정만 핀하면 호가·체결 표본이 판정 결과에 조건부가 돼, "도착 시점
    # 체결 흐름이 선정에 보탬이 되는가"를 그 표본으로는 영영 물을 수 없다
    # (연구 오류 분류 1번). 장전 코호트는 하루 12~23 종목이라 상한 30 안에 들고,
    # 시가 진입이 유일하게 안정적이었던 구간이기도 하다. 장중은 그대로 매수만.
    if dt.datetime.now(KST).time() <= PRE_MARKET_PIN_UNTIL:
        _pin_for_tick_collection(ticker.value)

    # Entries are BUY-only: KRX retail can't short, and no SELL-side rule
    # was evaluated (dev had n=6 bearish main-subject pairs).
    if not sentiment.is_bullish:
        return

    # 매수 판정이 난 종목을 scalp-it 수집기에 넘겨 체결·호가를 쌓게 한다.
    # 지금 `ticks`/`quotes` 는 우리가 실제로 산 종목의 21.4% 만 덮고 있어,
    # 체결강도·호가 잔량이 이 프로젝트에서 유일하게 검증하지 못한 가설로
    # 남아 있다. 하루 약 20 종목이고 수집기는 60 초마다 이 파일을 다시 읽는다.
    _pin_for_tick_collection(ticker.value)

    # 뉴스 신호 + 추격 금지 필터 + 합성은 `news_entry.build_entry_candidate` 에
    # 있다 -- 리플레이(`application/replay`)가 같은 함수를 불러 같은 판단을 한다.
    try:
        candidate = build_entry_candidate(
            article, ticker, features, broker, db_client, gen, expires_at
        )
    except Exception:
        logger.exception("news_signal_poller: entry filter failed", ticker=ticker.value)
        return
    if candidate is None:
        return
    composite = candidate.signal

    if paper_seen is not None:
        paper_seen.add(pair_key)
        saved = composite  # in memory only; AutoTrader looks it up by its id
    else:
        try:
            async with UnitOfWork(db) as uow:
                saved = await uow.signals.add(composite)
                await uow.commit()
        except Exception:
            logger.exception("news_signal_poller: failed to persist signal", ticker=ticker.value)
            return

    logger.info(
        "news_signal_poller: ACTIONABLE SIGNAL PERSISTED",
        signal_id=str(saved.id),
        ticker=ticker.value,
        name=stock.name,
        direction=composite.direction.value,
        news_score=round(sentiment.score, 3),
        pre_entry_move=composite.metadata["pre_entry_move"],
        prev_close=composite.metadata.get("prev_close"),
        prev_close_source=composite.metadata.get("prev_close_source"),
        article_title=article.title,
    )

    if trader is not None:
        if pending is not None:
            # Entered after the whole poll is judged, in rank_batch order.
            pending.append((saved, candidate.surprise, candidate.score))
            return
        try:
            await trader.enter(saved)
        except Exception:
            logger.exception("news_signal_poller: trader.enter failed", ticker=ticker.value)


async def enter_batch(trader: AutoTrader, pending: list) -> None:
    """Enter one poll's signals in `rank_batch` order; one failure never stops the rest.

    Args:
        trader: The auto trader.
        pending: ``(signal, surprise, score)`` triples collected by ``process_pair``.
    """
    ranked = rank_batch(pending)
    logger.info(
        "news_signal_poller: entering batch by surprise", order=[s.ticker.value for s in ranked]
    )
    for signal in ranked:
        try:
            await trader.enter(signal)
        except Exception:
            logger.exception("news_signal_poller: trader.enter failed", ticker=signal.ticker.value)


async def process_article(
    article: NewsArticle,
    stocks: dict[str, StockInfo],
    stale_before: dt.datetime,
    expires_at: dt.datetime,
    **deps: object,
) -> None:
    """Judge every known tagged company of a fresh article during the session.

    Fetches and archives the article detail (full body) under `data/toss_detail/` first,
    unless every known pair is already in today's `JudgmentLog` (a restart re-polling judged
    articles): `process_pair` would skip each of them, so the detail is not fetched again.
    Errors from the detail fetch or archive propagate to the poll loop, which logs them.

    Args:
        article: The polled article.
        stocks: Stock master by six-digit code.
        stale_before: Articles published before this (previous session close) are skipped.
        expires_at: Signal expiry; nothing is judged at or after it.
        **deps: ``toss_detail`` (``detail_scraper()`` for the detail fetch) plus the remaining
            ``process_pair`` keyword arguments.
    """
    # Published before the previous session closed: that session already
    # had the chance to trade it, and the eval never measured such articles
    # (every labeled pair traded on its first session after publication).
    if article.published_at < stale_before:
        return
    if dt.datetime.now(KST) >= expires_at:
        return
    known = [(t, stocks[t.value]) for t in article.tickers if t.value in stocks]
    if not known:
        return
    judgments = typing.cast(JudgmentLog, deps["judgments"])
    if all(judgments.seen(judgment_key(article, ticker)) for ticker, _stock in known):
        return

    full_body_text: str | None = None
    toss_detail = deps.pop("toss_detail")
    detail = await fetch_article_detail(toss_detail, str(article.url))  # type: ignore[arg-type]
    if detail is not None:
        day_dir = DETAIL_ARCHIVE_DIR / dt.datetime.now(KST).date().isoformat()
        day_dir.mkdir(parents=True, exist_ok=True)
        (day_dir / f"{article.id}.json").write_text(
            json.dumps(detail, ensure_ascii=False), encoding="utf-8"
        )
        full_body_text = extract_full_body(detail) or None

    for ticker, stock in known:
        await process_pair(
            article,
            ticker,
            stock,
            expires_at=expires_at,
            full_body_text=full_body_text,
            **deps,  # type: ignore[arg-type]
        )


async def run(
    *,
    once: bool,
    stop_at: dt.time,
    execute: bool,
    confirm_real: bool,
    exits_until: dt.time = EXITS_UNTIL,
    paper: bool = False,
) -> None:
    """Hold this mode's single-instance lock, then poll/trade until the stop time.

    Returns without doing anything (after an ERROR log) if another poller of the same
    mode holds the lock.

    Args:
        once: Poll once and return.
        stop_at: Stop news polling at this KST time.
        execute: Hand persisted BUY signals to ``AutoTrader``.
        confirm_real: Send real orders (requires ``execute``).
        exits_until: With a trader, keep managing exits until this KST time.
        paper: Paper orders on real quotes, with paper lock, ledger and kill switch.
    """
    lock_path = PAPER_POLLER_LOCK_PATH if paper else POLLER_LOCK_PATH
    lock = InstanceLock(lock_path)
    try:
        lock.acquire()
    except AlreadyRunning:
        try:
            holder_pid = lock_path.read_text(encoding="utf-8").strip() or "unknown"
        except OSError:
            holder_pid = "unknown"
        # ERROR, not WARNING: if the holder is a hand-started poller, the cron
        # daemon's restart loop keeps landing here and live trading idles all day.
        logger.error(
            "news_signal_poller: another poller holds the instance lock -- exiting "
            "(if that is a hand-started poller during market hours, the live daemon is idle)",
            lock=str(lock_path),
            holder_pid=holder_pid,
        )
        return
    try:
        await _run_locked(
            once=once,
            stop_at=stop_at,
            execute=execute,
            confirm_real=confirm_real,
            exits_until=exits_until,
            paper=paper,
        )
    finally:
        lock.release()


#: kr_quant statement timeout for the daemon's client. The no-chase filter's cold
#: minute_bars read took ~15 s on 2026-10-13; a timed-out read falls back to the daily
#: close (`entry_filter`), it never drops the pair.
DB_STATEMENT_TIMEOUT_S = 30


def log_no_chase_basis(
    db_client: QuantAirflowDBClient, today: dt.date, prior_session: dt.date
) -> None:
    """Startup line `no_chase_basis=...` (replay_parity.check_no_chase_basis reads it) and a
    warning if the prior session's regular minute bars are missing.

    The diagnostic query is best-effort: a DB error is logged and startup goes on --
    raising here killed `_run_locked` and the daemon wrapper restarted it every 5 s,
    reconnecting Kiwoom each time without a disconnect.

    Args:
        db_client: kr_quant client.
        today: Today's date (decides regular vs daily basis).
        prior_session: The previous trading day.
    """
    logger.info(
        "news_signal_poller: no-chase basis",
        no_chase_basis="regular" if today >= REGULAR_CLOSE_FROM else "daily",
        regular_close_from=str(REGULAR_CLOSE_FROM),
    )
    # The filter measures against the prior regular-session close from minute bars
    # (scalp-it's 15:45 cron). If they are missing for the prior session, every ticker
    # falls back to the after-market-inclusive daily close -- say so at startup.
    # (Also warms the minute_bars chunk; the first cold read took ~15 s on 2026-10-13.)
    try:
        regular = db_client.get_regular_session_close(
            Ticker(value=SESSION_PROBE_CODE),
            before=today,
            lookback_days=PRIOR_SESSION_LOOKBACK_DAYS,
        )
    except Exception:
        logger.exception("news_signal_poller: regular-close startup check failed, continuing")
        return
    if regular is None or regular.date < prior_session:
        logger.warning(
            "news_signal_poller: prior-session regular minute bars missing, "
            "no-chase falls back to the daily close",
            prior_session=str(prior_session),
            regular_close_date=None if regular is None else str(regular.date),
        )


async def _run_locked(
    *,
    once: bool,
    stop_at: dt.time,
    execute: bool,
    confirm_real: bool,
    exits_until: dt.time,
    paper: bool,
) -> None:
    """Build the clients and run the poll/manage loop; called with the instance lock held.

    Args:
        once: Poll once and return.
        stop_at: Stop news polling at this KST time.
        execute: Hand persisted BUY signals to ``AutoTrader``.
        confirm_real: Send real orders (requires ``execute``).
        exits_until: With a trader, keep managing exits until this KST time.
        paper: Paper orders on real quotes, with paper ledger, judgments and kill switch.

    Raises:
        pydantic.ValidationError: If ``GPTQ_DATABASE_URL`` (checked before the database
            manager is built), ``KIWOOM_APP_KEY`` or ``KIWOOM_APP_SECRET`` is not set.
    """
    db = DatabaseManager(database_url=GptqDatabaseEnv().database_url.get_secret_value())
    kiwoom_env = KiwoomEnv()
    api = KiwoomAPI(
        app_key=kiwoom_env.app_key.get_secret_value(),
        app_secret=kiwoom_env.app_secret.get_secret_value(),
        is_mock=kiwoom_env.is_mock,
    )
    broker = KiwoomBroker(api=api)
    if not broker.connect():
        logger.error("news_signal_poller: broker connect failed, exiting")
        return

    # A hung kr_quant query would stall the poll loop (the filter runs per judged pair).
    db_client = QuantAirflowDBClient(statement_timeout_s=DB_STATEMENT_TIMEOUT_S)
    # min_confidence=0: the BUY set must be exactly score > SIGNAL_THRESHOLD,
    # the rule that was evaluated (see anthropic_client.ArticleFeatures).
    gen = SignalGenerator(SignalConfig(min_confidence=0.0))

    today = dt.date.today()
    # The daemon cannot run without these two; on a DB error exit cleanly (the wrapper
    # restarts in 5 s) instead of leaving the Kiwoom session connected.
    try:
        stocks = db_client.get_stock_master()
        prior_bars = db_client.get_adjusted_daily_bars(
            Ticker(value=SESSION_PROBE_CODE),
            start=today - dt.timedelta(days=PRIOR_SESSION_LOOKBACK_DAYS),
            end=today - dt.timedelta(days=1),
        )
    except Exception:
        logger.exception("news_signal_poller: kr_quant startup read failed, exiting")
        broker.disconnect()
        db_client.close()
        return
    if not prior_bars:
        logger.error("news_signal_poller: cannot determine previous trading day, exiting")
        broker.disconnect()
        db_client.close()
        return
    stale_before = session_close_kst(prior_bars[-1].date)
    expires_at = session_close_kst(today)
    # The no-chase filter measures against the prior regular-session close from minute
    # bars (scalp-it's 15:45 cron). If they are missing for the prior session, every
    # ticker falls back to the after-market-inclusive daily close -- say so at startup.
    # (Also warms the minute_bars chunk; the first cold read took ~15 s on 2026-10-13.)
    log_no_chase_basis(db_client, today, prior_bars[-1].date)

    # Articles are marked seen when polled. Polling before the open would
    # burn them on a pre-open quote (the eval entered pre-market news at the
    # opening price), so wait for the opening auction to print.
    if not once:
        first_poll_at = dt.datetime.combine(today, FIRST_POLL, tzinfo=KST)
        wait = (first_poll_at - dt.datetime.now(KST)).total_seconds()
        if wait > 0:
            logger.info("news_signal_poller: waiting for market open", seconds=int(wait))
            await asyncio.sleep(wait)

    # The order path (execute_trade, AutoTrader) reads the kill switch and the DART
    # cache through `tools` globals whose defaults are cwd-relative; pin both to this
    # checkout's absolute paths so a poller started from another cwd still sees them.
    # 종이매매는 `data/paper_STOP` 만 따른다. 기본값은 실매매 스위치
    # `data/live_STOP` 이라, 실매매를 멈춰 두면 종이 진입까지 전부 거부됐다
    # -- 09-17·09-18 이틀 동안 실제로 74 건이 그렇게 거부돼, 판정 기록은
    # 쌓였는데 "무엇을 샀을 것인가"는 한 건도 안 남았다. 폴러 루프는 이미
    # 모드별로 나뉘어 있었고(위 `stop_now`) 주문 경로만 안 따르고 있었다.
    # 프로세스당 한 모드이고 잠금이 두 폴러를 막으므로 전역 치환이 안전하다.
    from daytrade_it.interfaces.mcp import tools as _mcp_tools  # noqa: PLC0415

    _mcp_tools._KILL_SWITCH_PATH = PAPER_KILL_SWITCH_PATH if paper else KILL_SWITCH_PATH
    _mcp_tools._DART_DB_PATH = DART_DB_PATH

    trader: AutoTrader | None = None
    if execute and paper:
        # Imported here so the live poller never loads the paper engine.
        from daytrade_it.infrastructure.brokers.core_paper_broker import (  # noqa: PLC0415
            CorePaperBroker,
        )

        # live=True: AutoTrader places nothing when live=False. Orders go to
        # the in-process paper broker; quotes stay real (read-only).
        trader = AutoTrader(CorePaperBroker(broker), PAPER_LEDGER_DIR, live=True)
        logger.warning(
            "news_signal_poller: auto-trading enabled",
            live=False,
            mode="PAPER (krx-quant-core PaperBroker on real quotes)",
            ledger=str(PAPER_LEDGER_DIR),
        )
    elif execute:
        trader = AutoTrader(broker, LEDGER_DIR, live=confirm_real)
        logger.warning(
            "news_signal_poller: auto-trading enabled",
            live=confirm_real,
            mode="LIVE ORDERS" if confirm_real else "dry run (no --confirm-real)",
        )

    try:
        judgments = JudgmentLog(JUDGMENT_DIR_PAPER if paper else JUDGMENT_DIR, today)
        paper_seen: set[str] | None = set() if paper else None
        async with (
            AnthropicClient() as claude,
            TossNewsClient() as news_client,
            detail_scraper() as toss_detail,
        ):
            next_news_poll = dt.datetime.now(KST)
            kill_logged = False
            while True:
                now = dt.datetime.now(KST)
                # No trader: nothing to manage after news stops. With a
                # trader, keep managing exits through the closing auction --
                # stopping at 15:20 left an unfilled last sell held overnight.
                exit_at = stop_at if trader is None else max(stop_at, exits_until)
                if not once and now.time() >= exit_at:
                    logger.info("news_signal_poller: exiting", at=str(exit_at))
                    break
                news_open = once or now.time() < stop_at

                # Exits keep running even with the kill switch on: stopping
                # here would leave the day's positions held overnight.
                if trader is not None:
                    try:
                        trader.manage()
                    except Exception:
                        logger.exception("news_signal_poller: trader.manage failed")
                    # 보유 중인 종목은 종가까지 핀을 연장한다 -- 청산 판단은
                    # 구독이 warm-up 된 유일한 자리라 미시구조를 실제로 쓸 수 있다.
                    try:
                        for _held in trader.last_held:  # manage() 가 방금 읽은 보유
                            _pin_for_tick_collection(_held, held=True)
                    except Exception:  # noqa: BLE001 -- 수집이 매매를 막지 않는다
                        logger.warning("news_signal_poller: held-pin refresh failed")

                _sweep_tick_pins()  # 만료된 핀을 실제로 뺀다

                # 모드별 스위치를 본다. 종이매매는 `data/paper_STOP` 만 따르므로,
                # 실매매가 `data/live_STOP` 으로 멈춰 있는 동안에도 판정·기록은
                # 계속 쌓인다. 그 기록이 지금 이 프로젝트의 병목이다 -- 신뢰할 수
                # 있는 아카이브 날짜가 09-14, 09-15 이틀뿐이라 모든 판단이 거기서
                # 막힌다. 멈춘 날을 데이터 없는 날로 버리지 않기 위한 구분이다.
                stop_now = (
                    kill_switch_active() if paper_seen is None else PAPER_KILL_SWITCH_PATH.exists()
                )
                if stop_now:
                    if not kill_logged:
                        logger.warning(
                            "news_signal_poller: kill switch active -- no new signals or "
                            "entries; exits still managed",
                            switch=str(
                                KILL_SWITCH_PATH if paper_seen is None else PAPER_KILL_SWITCH_PATH
                            ),
                        )
                        kill_logged = True
                elif news_open and now >= next_news_poll:
                    next_news_poll = now + dt.timedelta(seconds=news_client.poll_interval)
                    try:
                        new_articles = await news_client.poll_once()
                    except Exception:
                        logger.exception(
                            "news_signal_poller: poll_once failed, will retry next interval"
                        )
                        new_articles = []

                    pending: list = []
                    for article in new_articles:
                        # One bad article must not kill the loop: the restart would
                        # lose this batch's pending BUYs (already persisted, so DB
                        # dedup skips them) and could crash-loop on the same article.
                        try:
                            await process_article(
                                article,
                                stocks,
                                stale_before,
                                expires_at,
                                claude=claude,
                                broker=broker,
                                db_client=db_client,
                                gen=gen,
                                db=db,
                                trader=trader,
                                judgments=judgments,
                                toss_detail=toss_detail,
                                pending=pending,
                                paper_seen=paper_seen,
                            )
                        except Exception:
                            logger.exception(
                                "news_signal_poller: article failed", article_id=str(article.id)
                            )
                    if trader is not None and pending:
                        await enter_batch(trader, pending)

                if once:
                    break
                await asyncio.sleep(MANAGE_TICK_SECONDS)
    finally:
        if trader is not None and not once and dt.datetime.now(KST).time() >= exits_until:
            try:
                trader.report_leftovers()
            except Exception:
                logger.exception("news_signal_poller: leftover position report failed")
        broker.disconnect()
        db_client.close()
        await db.engine.dispose()


def _parse_time(value: str) -> dt.time:
    """Parse an `HH:MM` command-line time.

    Args:
        value: Time string.

    Returns:
        The time.

    Raises:
        ValueError: If ``value`` is not `HH:MM` with a valid hour and minute.
    """
    hour, minute = value.split(":")
    return dt.time(int(hour), int(minute))


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser (the module docstring is its description).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Poll once and exit (for testing/cron)")
    parser.add_argument(
        "--stop-at",
        type=_parse_time,
        default=DEFAULT_STOP_TIME,
        help="Stop news polling at this local time, HH:MM (default 15:20)",
    )
    parser.add_argument(
        "--exits-until",
        type=_parse_time,
        default=EXITS_UNTIL,
        help="With --execute, keep managing exits until HH:MM (default 15:30)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Hand persisted BUY signals to AutoTrader (dry run unless --confirm-real)",
    )
    parser.add_argument(
        "--confirm-real",
        action="store_true",
        help="With --execute: send REAL orders to the live account",
    )
    parser.add_argument(
        "--paper",
        action="store_true",
        help="With --execute: paper orders on real quotes (ledger data/auto_trader_paper)",
    )
    return parser


def parse_args(
    parser: argparse.ArgumentParser, argv: list[str] | None = None
) -> argparse.Namespace:
    """Parse and cross-check the flags.

    Args:
        parser: Parser from ``build_parser``.
        argv: Arguments; None reads ``sys.argv``.

    Returns:
        The parsed arguments.

    Raises:
        SystemExit: If parsing fails or the flags conflict (``--confirm-real`` or
            ``--paper`` without ``--execute``, or ``--paper`` with ``--confirm-real``).
    """
    args = parser.parse_args(argv)
    if args.confirm_real and not args.execute:
        parser.error("--confirm-real requires --execute")
    if args.paper and args.confirm_real:
        parser.error("--paper and --confirm-real are mutually exclusive")
    if args.paper and not args.execute:
        parser.error("--paper requires --execute")
    return args


def main() -> None:
    """Parse the command line and run the daemon."""
    args = parse_args(build_parser())
    asyncio.run(
        run(
            once=args.once,
            stop_at=args.stop_at,
            execute=args.execute,
            confirm_real=args.confirm_real,
            exits_until=args.exits_until,
            paper=args.paper,
        )
    )


if __name__ == "__main__":
    main()
