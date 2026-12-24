#!/usr/bin/env python
"""전진 승격 게이트를 장부에 돌린다 -- 매일 15:50 크론, 결과는 data/eval/forward_gate/.

    uv run python scripts/eval/forward_gate.py            # 실매매+종이 장부 전체 + 정규장 기준 구간
    uv run python scripts/eval/forward_gate.py --since 2026-09-21 --n-trials 200
    uv run python scripts/eval/forward_gate.py --ledgers paper   # 종이 장부만 → paper/ 아래, 기록용

공식 출력(`latest.*`, 재개 조건 파일)은 `--ledgers both`(기본, 크론)만 쓴다. 판정은 그 실행의
정규장 기준 구간 보고서로만, G7 을 채운 뒤에 한다. 장부·판정 파일을 손으로 고쳤으면 새 amend
파일(수정 전·후 내용 + 브로커 체결 기록) 없이는 그 보고서로 판정하지 않는다
(`docs/research/frozen/2026-10-13-no-chase-regular-close-amend3.json`).

입력(`LEDGER_DIRS`, 이 네 디렉터리만 -- glob 으로 합치지 않는다): 거래 장부
data/auto_trader/(실매매)·data/auto_trader_paper/(종이) 의 YYYY-MM-DD.jsonl, 무작위 대조용
매수 풀 data/news_judgments/·data/news_judgments_paper/ (그날 쓴 장부와 같은 종류만),
KR_QUANT_DB 의 minute_bars (청산가 = 청산 제출 시각 봉 종가, 대조 = 판정 직후 봉 시가
진입·15:00 봉 종가 청산). 비용은 왕복 36.7bp 고정 차감. `--ledgers both`(기본)에서 같은
날짜 장부가 둘 다 있으면 실매매 장부를 쓰고 `ledger_overlap_days` 에 남긴다. 읽을 수 없는
줄은 건너뛰고 `unreadable_lines` 에 남기며, 하나라도 있으면 promote 를 내린다
(`docs/research/frozen/2026-10-13-no-chase-regular-close-amend2.json`, #19·#20). 거래로 세지 못한
진입(`uncounted_entries`, 예: 청산 주문이 한 번도 안 나감)과 장이 열렸는데 분봉이 없어 빠진 날
(`missing_bar_days`)도 남기고 promote 를 내린다(`…-amend4.json`).

판정은 숫자만 적는다 -- 7개 전부 통과(`promote: true`)가 아니면 실매매 재개 논의도 하지 않는다.

구간 두 개를 쓴다(`docs/research/frozen/2026-10-13-no-chase-regular-close-amend1.json`):
- `--since`(기본 2026-09-14) → `latest.*`·`<오늘>.md`. 지금까지의 기록 그대로다. 2026-10-12 까지는 추격 금지(R17)
  전일 종가가 애프터마켓 포함 일봉 종가였고 2026-10-13 부터 정규장 종가라 두 규칙이 섞인다.
- 정규장 기준 구간 `entry_filter.REGULAR_CLOSE_FROM`(2026-10-13)~ → `regular_close/latest.*`·`regular_close/<오늘>.md`.
  현재 규칙의 전진 기록은 이쪽이다. `--no-regular-segment` 로 끈다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import statistics as st
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg2

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from daytrade_it.application.research.forward_gate import (  # noqa: E402
    ROUND_TRIP_TOLL_BP,
    Trade,
    drop_days_without_market,
    gate_report,
    ledger_trades,
    uncounted_entries,
)
from daytrade_it.application.signals.entry_filter import REGULAR_CLOSE_FROM  # noqa: E402
from daytrade_it.infrastructure.external.anthropic_client import SIGNAL_THRESHOLD  # noqa: E402
from daytrade_it.shared.jsonl import read_jsonl  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
OUT = DATA / "eval" / "forward_gate"
#: 정규장 종가 기준 추격 금지(R17) 구간의 출력. 기존 `OUT/latest.*` 는 그대로 둔다.
REGULAR_OUT = OUT / "regular_close"

#: 장부 종류 → (거래 장부 디렉터리, 판정 디렉터리), `DATA` 아래. 이 넷만 읽는다 -- 예전
#: glob(`auto_trader*`, `news_judgments*`)은 같은 날짜를 두 번 세고 백업 디렉터리까지 섞었다(#20).
LEDGER_DIRS: dict[str, tuple[str, str]] = {
    "live": ("auto_trader", "news_judgments"),
    "paper": ("auto_trader_paper", "news_judgments_paper"),
}
#: `--ledgers` 값 → 읽을 종류. 순서가 우선순위다: 같은 날짜가 둘 다 있으면 앞쪽(live)을 쓴다.
#: live → paper 디렉터리 순은 예전 glob 정렬 순서와 같아 난수 소비 순서가 바뀌지 않는다.
LEDGER_CHOICES: dict[str, tuple[str, ...]] = {
    "both": ("live", "paper"),
    "live": ("live",),
    "paper": ("paper",),
}
#: DB 연결 대기 상한(초). 없으면 DB 가 응답하지 않을 때 15:50 크론이 멈춘다(#20). 레포 관례
#: (replay_parity·build_replay_events·preopen_check)와 같다.
DB_CONNECT_TIMEOUT_S = 5

#: 공식 출력(`OUT/latest.*`·`REGULAR_OUT/latest.*`, 재개 조건 파일)을 쓰는 유일한 `--ledgers` 값.
#: 다른 값의 부분집합 결과는 `<출력>/<ledgers>/` 아래에만 쓰는 기록용이다(amend3).
OFFICIAL_LEDGERS = "both"

#: 장이 열린 날이면 분봉·일봉이 반드시 있는 종목(삼성전자).
SESSION_PROBE = "005930"
#: 분봉 조회 하나의 서버 쪽 제한(ms). 잠금에 걸린 조회가 15:50 크론을 끝없이 붙잡지 않게 한다.
DB_STATEMENT_TIMEOUT_MS = 120_000


def _dsn() -> str:
    dsn = os.environ.get("KR_QUANT_DB")
    if not dsn:
        env = ROOT.parent / "quant-airflow" / ".env"
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("KR_QUANT_DB="):
                dsn = line.split("=", 1)[1].strip().strip("\"'")
    if not dsn:
        sys.exit("KR_QUANT_DB 가 없다")
    # 2026-10-07 까지는 trader 의 로컬 리플리카(localhost:5432)로 바꿔 읽었다. trader 를
    # 처분해 리플리카가 없다 — 그 치환이 남아 10-07 15:50 크론이 Connection refused 로 죽었다.
    return dsn


class Bars:
    """`minute_bars` 를 (종목, 날짜)별로 한 번만 읽어 두는 캐시.

    `prefetch` 는 한 날짜의 여러 종목을 `code = any(%s)` 한 번으로 읽는다(#26). 캐시에 담기는
    값은 종목·날짜별 조회(`day` 의 캐시 미스)와 같다: 같은 하루 경계(`ts` 는 시간대 없는 KST,
    `at time zone` 없음), 종목 안에서 `ts` 순, 봉이 없는 종목은 빈 목록.
    """

    def __init__(self, cur):
        self.cur = cur
        self.cache: dict = {}
        self._sessions: dict[dt.date, bool] = {}

    def prefetch(self, day: dt.date, codes) -> None:
        """`day` 의 `codes` 중 캐시에 없는 종목을 한 번의 조회로 캐시에 담는다.

        DB 가 요청하지 않은 종목 문자열을 돌려주면(예: 공백을 채운 code) 아무것도 담지 않는다 --
        그 날짜는 `day` 가 예전처럼 종목별로 조회한다.
        open·close 가 NULL 인 봉이 있는 종목도 담지 않는다 -- 예전 경로가 그 키를 실제로 읽을
        때만 같은 지점에서 실패하도록, 미리 읽기가 게이트를 새로 멈추지 않게 한다.
        """
        todo = sorted({c for c in codes if (c, day) not in self.cache})
        if not todo:
            return
        self.cur.execute(
            "select code, ts, open, close from minute_bars "
            "where code = any(%s) and ts>=%s and ts<%s order by code, ts",
            (todo, day, day + dt.timedelta(days=1)),
        )
        got: dict[str, list] = {c: [] for c in todo}
        unreadable: set[str] = set()
        for code, ts, open_, close in self.cur.fetchall():
            if code not in got:
                return
            if open_ is None or close is None:
                unreadable.add(code)
                continue
            got[code].append((ts, float(open_), float(close)))
        for code, rows in got.items():
            if code not in unreadable:
                self.cache[(code, day)] = rows

    def day(self, code: str, day: dt.date):
        k = (code, day)
        if k not in self.cache:
            self.cur.execute(
                "select ts, open, close from minute_bars where code=%s and ts>=%s and ts<%s order by ts",
                (code, day, day + dt.timedelta(days=1)),
            )
            self.cache[k] = [(r[0], float(r[1]), float(r[2])) for r in self.cur.fetchall()]
        return self.cache[k]

    def is_session(self, day: dt.date) -> bool:
        """`day` 에 장이 열렸나: `SESSION_PROBE` 의 분봉 또는 일봉 행이 있으면 True.

        거래 종목의 분봉이 없다는 것만으로는 휴장과 분봉 수집 실패를 구별할 수 없다. 일봉은 행이
        있는지만 본다(값은 쓰지 않는다). 당일은 일봉 적재 전이라 분봉까지 없으면 False 다 --
        다음 날 실행이 바로잡는다.
        """
        if day not in self._sessions:
            if not self.day(SESSION_PROBE, day):
                self.cur.execute(
                    "select count(*) from daily_bars where code=%s and date=%s",
                    (SESSION_PROBE, day),
                )
                self._sessions[day] = self.cur.fetchall()[0][0] > 0
            else:
                self._sessions[day] = True
        return self._sessions[day]

    def close_at_or_after(self, code: str, ts: dt.datetime, fallback: float) -> float:
        for row in self.day(code, ts.date()):
            if row[0] >= ts:
                return row[2]
        return fallback

    def open_after(self, code: str, ts: dt.datetime):
        for row in self.day(code, ts.date()):
            if row[0] >= ts:
                return row[1]
        return None

    def close_by(self, code: str, day: dt.date, t=dt.time(15, 0)):
        tgt = dt.datetime.combine(day, t)
        last = None
        for row in self.day(code, day):
            if row[0] <= tgt:
                last = row[2]
        return last


@dataclass(frozen=True)
class LedgerFile:
    """한 날짜의 거래 장부 파일.

    Attributes:
        day: 거래일(파일 이름).
        kind: `LEDGER_DIRS` 의 키(live·paper).
        path: 장부 파일 경로.
    """

    day: dt.date
    kind: str
    path: Path


def select_ledgers(
    data_dir: Path, kinds: tuple[str, ...], since: dt.date
) -> tuple[list[LedgerFile], list[dt.date]]:
    """`since` 이후 읽을 장부 파일(읽는 순서)과, 앞 종류에 밀려 버린 날짜.

    `kinds` 순서대로 각 디렉터리의 날짜 파일을 날짜순으로 모은다. 이미 앞 종류에서 고른
    날짜는 건너뛰고 겹친 날짜로 돌려준다. 이름이 날짜가 아닌 파일은 장부가 아니다.
    """
    chosen: set[dt.date] = set()
    files: list[LedgerFile] = []
    overlap: set[dt.date] = set()
    for kind in kinds:
        for path in sorted((data_dir / LEDGER_DIRS[kind][0]).glob("*.jsonl")):
            try:
                day = dt.date.fromisoformat(path.stem)
            except ValueError:
                continue
            if day < since:
                continue
            if day in chosen:
                overlap.add(day)
                continue
            chosen.add(day)
            files.append(LedgerFile(day, kind, path))
    return files, sorted(overlap)


def read_rows(path: Path, data_dir: Path, unreadable: dict[str, list[int]]) -> list[dict]:
    """JSONL 을 읽고, 읽을 수 없는 줄 번호를 `unreadable[data_dir 기준 경로]` 에 남긴다."""
    read = read_jsonl(path)
    if read.bad_lines:
        unreadable[path.relative_to(data_dir).as_posix()] = read.bad_lines
    return read.rows


def collect_trades(
    bars, files: list[LedgerFile], data_dir: Path, unreadable: dict[str, list[int]]
) -> list[Trade]:
    """장부 파일들의 거래. 청산가 대체는 `bars.close_at_or_after`."""
    trades: list[Trade] = []
    # 종이 장부의 주문번호(P000001...)는 날마다 다시 시작하므로 장부 파일(=하루)별로 짝을 맞춘다.
    for f in files:
        trades += ledger_trades(
            read_rows(f.path, data_dir, unreadable),
            exit_price=bars.close_at_or_after,
            toll_bp=ROUND_TRIP_TOLL_BP,
        )
    return trades


def control_judged_at(j: dict) -> dt.datetime | None:
    """판정 행이 무작위 대조 풀 후보(score > 문턱, 14:30 이전 판정)면 판정 시각(KST naive)."""
    v = j.get("v2") or {}
    if (v.get("score") or 0) <= SIGNAL_THRESHOLD:
        return None
    jt = dt.datetime.fromisoformat(j["judged_at"]).replace(tzinfo=None)
    if jt.time() > dt.time(14, 30):
        return None
    return jt


def _rows_quietly(path: Path) -> list[dict]:
    """`bar_keys` 용 읽기: 없거나 읽을 수 없는 파일은 빈 목록(보고는 `read_rows` 가 한다)."""
    if not path.exists():
        return []
    try:
        return read_jsonl(path).rows
    except OSError:
        return []


def bar_keys(files: list[LedgerFile], data_dir: Path) -> dict[dt.date, set[str]]:
    """게이트가 읽을 분봉 키(날짜 → 종목), `Bars.prefetch` 용. 게이트 결과는 바꾸지 않는다.

    장부의 `exit_submitted`(청산가 대체·휴장일 판정)와, 청산이 있는 날 그 장부 종류 판정의
    대조 풀 후보(`control_judged_at`: 판정 시각 날짜와 장부 날짜)를 모은다. 빠뜨린 키는
    `Bars.day` 가 종목·날짜별로 따로 조회하고 남는 키는 쓰이지 않을 뿐이라, 쓸 수 없는 행은
    여기서 조용히 건너뛴다.
    """
    keys: dict[dt.date, set[str]] = {}
    for f in files:
        for e in _rows_quietly(f.path):
            if e.get("event") != "exit_submitted":
                continue
            try:
                exit_day = dt.datetime.fromisoformat(e["ts"]).replace(tzinfo=None).date()
                if isinstance(e["ticker"], str):
                    keys.setdefault(exit_day, set()).add(e["ticker"])
            except (KeyError, TypeError, ValueError):
                continue
    for f in files:
        if f.day not in keys:
            continue
        judgments = data_dir / LEDGER_DIRS[f.kind][1] / f"{f.day.isoformat()}.jsonl"
        for j in _rows_quietly(judgments):
            try:
                jt = control_judged_at(j)
                if jt is None:
                    continue
                if not isinstance(j["ticker"], str):
                    continue
                keys[f.day].add(j["ticker"])
                keys.setdefault(jt.date(), set()).add(j["ticker"])
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    return keys


def prefetch_bars(bars, files: list[LedgerFile], data_dir: Path) -> None:
    """`bar_keys` 를 날짜마다 한 번의 조회로 미리 읽는다 -- 조회 수가 날짜 수에 비례한다(#26)."""
    for day, codes in sorted(bar_keys(files, data_dir).items()):
        bars.prefetch(day, codes)


def random_control(
    bars,
    day_kind: dict[dt.date, str],
    rng: random.Random,
    data_dir: Path,
    unreadable: dict[str, list[int]],
    draws: int = 300,
) -> dict:
    """그날 매수 풀(score > 문턱, 14:30 이전 판정)에서 무작위 5종목, 판정 직후 봉 시가 → 15:00 종가.

    판정은 그날 쓴 장부 종류(`day_kind`)의 판정 디렉터리에서만 읽는다. 날짜를 live → paper
    디렉터리 순, 각 안에서 날짜순으로 돈다(예전 glob 정렬 순서 -- 난수 소비 순서가 같다).
    """
    pool: dict[dt.date, list[float]] = {}
    for kind, (_, judgment_dir) in LEDGER_DIRS.items():
        for day in sorted(d for d, k in day_kind.items() if k == kind):
            f = data_dir / judgment_dir / f"{day.isoformat()}.jsonl"
            if not f.exists():
                continue
            for j in read_rows(f, data_dir, unreadable):
                jt = control_judged_at(j)
                if jt is None:
                    continue
                ep = bars.open_after(j["ticker"], jt)
                xp = bars.close_by(j["ticker"], day)
                if ep and xp:
                    pool.setdefault(day, []).append((xp / ep - 1) * 1e4 - ROUND_TRIP_TOLL_BP)
    return {
        d: st.mean(st.mean(rng.sample(lst, min(5, len(lst)))) for _ in range(draws))
        for d, lst in pool.items()
        if lst
    }


def withhold_on_unreadable(rep: dict, unreadable: dict[str, list[int]]) -> None:
    """읽을 수 없는 입력 줄이 있으면 promote 를 내린다(amend2 verdict_rule).

    빠진 줄이 거래였는지 알 수 없으므로 그 보고서로는 재개를 논의하지 않는다. 7개 조건의
    결과는 `promote_gates` 에 그대로 남는다.
    """
    rep["unreadable_lines"] = dict(sorted(unreadable.items()))
    rep["promote_gates"] = rep["promote"]
    if unreadable:
        n = sum(len(v) for v in unreadable.values())
        rep["promote"] = False
        rep["promote_withheld"] = f"{n} unreadable input line(s) in {len(unreadable)} file(s)"


def withhold(rep: dict, reason: str) -> None:
    """promote 를 내리고 이유를 덧붙인다(7개 조건 결과는 `promote_gates` 에 남는다)."""
    rep["promote"] = False
    rep["promote_withheld"] = "; ".join(filter(None, [rep.get("promote_withheld"), reason]))


def collect_uncounted(files: list[LedgerFile], holidays: list[dt.date]) -> dict[str, list[str]]:
    """거래로 세지 못한 진입(날짜 → 종목). 휴장으로 뺀 날(`holidays`)은 넣지 않는다."""
    out: dict[str, list[str]] = {}
    for f in files:
        for day, ticker in uncounted_entries(_rows_quietly(f.path)):
            if day not in holidays:
                out.setdefault(day.isoformat(), []).append(ticker)
    return dict(sorted(out.items()))


def withhold_on_missing_trades(
    rep: dict, uncounted: dict[str, list[str]], missing_bar_days: list[dt.date]
) -> None:
    """7개 조건에 들어가지 않은 실제 거래가 있으면 promote 를 내린다(amend4 verdict_rule).

    `uncounted` 는 청산 기록이 없는 등 손익을 셀 수 없는 진입, `missing_bar_days` 는 장이 열렸는데
    거래 종목의 분봉이 하나도 없어 통째로 빠진 날이다. `withhold_on_unreadable` 뒤에 부른다.
    """
    rep["uncounted_entries"] = uncounted
    rep["missing_bar_days"] = [d.isoformat() for d in missing_bar_days]
    if uncounted:
        n = sum(len(v) for v in uncounted.values())
        withhold(rep, f"{n} entry(ies) not counted as trades on {len(uncounted)} day(s)")
    if missing_bar_days:
        withhold(rep, f"{len(missing_bar_days)} session(s) dropped for missing minute bars")


def gate_since(
    bars,
    since: dt.date,
    *,
    n_trials: int,
    seed: int,
    ledgers: str = "both",
    data_dir: Path = DATA,
) -> dict:
    """`since` 이후 `ledgers` 장부 거래에 7개 게이트를 돌린 보고서."""
    files, overlap = select_ledgers(data_dir, LEDGER_CHOICES[ledgers], since)
    prefetch_bars(bars, files, data_dir)
    unreadable: dict[str, list[int]] = {}
    trades = collect_trades(bars, files, data_dir, unreadable)
    trades, holidays = drop_days_without_market(trades, lambda code, day: bool(bars.day(code, day)))
    days = {t.day for t in trades}
    kind_of = {f.day: f.kind for f in files}
    day_kind = {d: kind_of[d] for d in days if d in kind_of}
    rng = random.Random(seed)
    control = random_control(bars, day_kind, rng, data_dir, unreadable)
    rep = gate_report(trades, control, n_trials=n_trials, seed=seed)
    rep["since"] = since.isoformat()
    rep["control_by_day_bp"] = {d.isoformat(): round(v, 1) for d, v in sorted(control.items())}
    rep["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
    rep["toll_bp"] = ROUND_TRIP_TOLL_BP
    rep["dropped_no_market_days"] = [d.isoformat() for d in holidays]
    rep["ledgers"] = ledgers
    rep["ledger_source_by_day"] = {d.isoformat(): k for d, k in sorted(day_kind.items())}
    rep["ledger_overlap_days"] = [d.isoformat() for d in overlap]
    withhold_on_unreadable(rep, unreadable)
    withhold_on_missing_trades(
        rep, collect_uncounted(files, holidays), [d for d in holidays if bars.is_session(d)]
    )
    return rep


def output_dirs(
    ledgers: str, out: Path = OUT, regular_out: Path = REGULAR_OUT
) -> tuple[Path, Path]:
    """`--ledgers` 값의 (전체 구간, 정규장 구간) 출력 디렉터리.

    `OFFICIAL_LEDGERS`(both)만 공식 경로에 쓴다. live·paper 는 `<out>/<ledgers>/`·
    `<regular_out>/<ledgers>/` -- 부분집합 결과가 재개 조건 파일을 덮어쓰지 않게(amend3).
    """
    if ledgers == OFFICIAL_LEDGERS:
        return out, regular_out
    return out / ledgers, regular_out / ledgers


def _replace_text(path: Path, text: str) -> None:
    """임시 파일에 쓰고 바꿔 넣는다 -- 쓰다가 죽어도 잘린 재개 조건 파일이 남지 않게."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_report(rep: dict, out: Path, label: str = "") -> str:
    """`out/latest.json`·`out/latest.md`·`out/<오늘>.md` 를 쓰고 md 를 돌려준다."""
    lines = [
        f"# forward gate{label} {rep['generated_at']} -- since {rep['since']} "
        f"days {len(rep['days'])} trades {rep['n_trades']} "
        f"median {rep['median_bp']:.1f}bp  promote={rep['promote']}",
        "",
        "| gate | value | ok |",
        "|---|---|---|",
    ]
    for name, g in rep["gates"].items():
        val = g.get("value", g.get("trades"))
        lines.append(
            f"| {name} | {val if isinstance(val, int) else f'{val:.3f}'} | {'PASS' if g['ok'] else 'FAIL'} |"
        )
    lines += [
        "",
        "per-day sum bp: " + ", ".join(f"{d} {v:+.0f}" for d, v in rep["per_day_sum_bp"].items()),
        "",
        f"ledgers: {rep.get('ledgers', 'both')}",
    ]
    if rep.get("ledger_overlap_days"):
        lines.append(
            "same date in both ledgers (live used, paper dropped): "
            + ", ".join(rep["ledger_overlap_days"])
        )
    if rep.get("unreadable_lines"):
        lines.append(
            f"UNREADABLE input lines -- promote withheld ({rep['promote_withheld']}): "
            + "; ".join(f"{p} lines {nums}" for p, nums in rep["unreadable_lines"].items())
        )
    if rep.get("uncounted_entries"):
        lines.append(
            "UNCOUNTED entries, not in the gates -- promote withheld: "
            + "; ".join(f"{d} {', '.join(t)}" for d, t in rep["uncounted_entries"].items())
        )
    if rep.get("dropped_no_market_days"):
        lines.append("dropped, no minute bars: " + ", ".join(rep["dropped_no_market_days"]))
    if rep.get("missing_bar_days"):
        lines.append(
            "MISSING minute bars on a trading day -- promote withheld: "
            + ", ".join(rep["missing_bar_days"])
        )
    md = "\n".join(lines)
    out.mkdir(parents=True, exist_ok=True)
    _replace_text(out / "latest.json", json.dumps(rep, indent=1, ensure_ascii=False, default=str))
    _replace_text(out / "latest.md", md + "\n")
    _replace_text(out / f"{dt.date.today().isoformat()}.md", md + "\n")
    return md


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", type=dt.date.fromisoformat, default=dt.date(2026, 9, 14))
    ap.add_argument(
        "--n-trials", type=int, default=200, help="이 정책까지 시도한 후보 수(Deflated Sharpe 용)"
    )
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument(
        "--ledgers",
        choices=sorted(LEDGER_CHOICES),
        default="both",
        help="읽을 장부: both(실매매+종이, 같은 날짜는 실매매) · live · paper",
    )
    ap.add_argument(
        "--no-regular-segment",
        action="store_true",
        help=f"정규장 종가 기준 구간({REGULAR_CLOSE_FROM}~) 보고서를 따로 쓰지 않는다",
    )
    args = ap.parse_args()

    out, regular_out = output_dirs(args.ledgers)
    tag = "" if args.ledgers == OFFICIAL_LEDGERS else f" [{args.ledgers} only, record-only]"
    conn = psycopg2.connect(
        _dsn(),
        connect_timeout=DB_CONNECT_TIMEOUT_S,
        options=f"-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}",
    )
    bars = Bars(conn.cursor())
    rep = gate_since(bars, args.since, n_trials=args.n_trials, seed=args.seed, ledgers=args.ledgers)
    # 두 보고서를 다 계산한 뒤에 쓴다 -- 판정에 쓰는 정규장 구간이 실패했는데 전체 구간만 새로
    # 쓰이면, 오늘 날짜의 latest.md 옆에 어제의 regular_close/latest.* 가 남는다.
    seg = None
    if not args.no_regular_segment:
        seg = gate_since(
            bars,
            max(args.since, REGULAR_CLOSE_FROM),
            n_trials=args.n_trials,
            seed=args.seed,
            ledgers=args.ledgers,
        )
    print(write_report(rep, out, tag))
    if seg is not None:
        print()
        print(write_report(seg, regular_out, f" (R17 regular close){tag}"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
