"""rr_entry_filter·volume_entry 의 run() 전체를 합성 입력으로 돌려 산출물을 고정한다.

두 측정기는 사전등록에 묶인 스크립트라 숫자가 바뀌면 안 된다. 이 테스트는 판정 파일·DB 를 합성 데이터로 바꿔
``run()`` 을 끝까지 돌리고(후보 → 매치드 널 → 분봉 재생 → 통계 → 판정 → 파일), 결과 JSON 과 거래 CSV 를
``golden/`` 의 값과 **정확히** 비교한다. 리팩터링·속도 개선 뒤에도 같은 입력에서 같은 바이트가 나와야 한다.

합성 입력에 들어 있는 경우: 2026-08-24 이전·이후(buy_share 조회), 2026-09-14 이후(정규장 분봉으로 일봉 교체),
정규장 분봉이 없는 종목(전일 종가 NaN → no_data), stocks 에 없는 종목, 분봉이 없는 종목, 이음매(시가 갭 > 30%),
같은 (종목, 날짜) 의 중복 판정, 읽을 수 없는 판정 행.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "eval"))

import rr_entry_filter  # noqa: E402
import volume_entry  # noqa: E402

GOLDEN = Path(__file__).parent / "golden"

N_CODES = 28
STAGE1_DAYS = (dt.date(2026, 8, 17), dt.date(2026, 9, 15))
STAGE2_DAYS = (dt.date(2026, 9, 16), dt.date(2026, 9, 22))
DAILY_FROM = dt.date(2026, 6, 1)
#: 2026-09-14 이후 정규장 분봉 집계가 없는 종목 — 전일 종가가 NaN 이 된다.
NO_SESSION_CODE = "000050"
#: 분봉이 아예 없는 종목.
NO_MINUTES_CODE = "000060"
#: 이 날 시가가 전일 종가보다 50% 높게 열린다 → 이음매 제외.
SEAM = ("000070", dt.date(2026, 8, 27))
#: 판정에는 있지만 stocks 에 없는 종목.
UNLISTED_CODE = "999990"


def _weekdays(first: dt.date, last: dt.date) -> list[dt.date]:
    out, d = [], first
    while d <= last:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _forced(code: str, day: dt.date) -> dict:
    """그 갈래가 반드시 나오게 넣는 양(+) 판정 한 건 (08:40 — 그날 가장 이른 판정)."""
    return {
        "code": code,
        "day": day,
        "at": f"{day.isoformat()}T08:40:00+09:00",
        "direction": 1,
        "persistence": "one_off",
        "reports_price_move": False,
    }


class SyntheticMarket:
    """합성 시세·판정. 같은 시드에서 항상 같은 값이다."""

    def __init__(self) -> None:
        rng = np.random.default_rng(20261220)
        self.codes = [f"{(i + 1) * 10:06d}" for i in range(N_CODES)]
        self.market = {c: ("거래소" if i % 2 == 0 else "코스닥") for i, c in enumerate(self.codes)}
        self.minute_days = _weekdays(STAGE1_DAYS[0], STAGE2_DAYS[1])
        self.minutes: dict[tuple[str, dt.date], np.ndarray] = {}
        daily_rows = []
        for code in self.codes:
            px = float(rng.integers(300, 4000)) * 10.0
            for day in _weekdays(DAILY_FROM, STAGE2_DAYS[1]):
                if (code, day) == SEAM:
                    px *= 1.5
                if day < self.minute_days[0]:
                    o = px
                    c = px = round(px * (1 + rng.normal(0, 0.02)) / 10) * 10.0
                    h, low = max(o, c) + 20.0, min(o, c) - 20.0
                    tv = float(rng.integers(2_000, 60_000))
                else:
                    bars = self._minute_bars(rng, px)
                    if code != NO_MINUTES_CODE:
                        self.minutes[(code, day)] = bars
                    o, c = bars[0, 1], bars[-1, 4]
                    h, low = bars[:, 2].max(), bars[:, 3].min()
                    tv = float((bars[:, 4] * bars[:, 5]).sum() / 1e6)
                    px = c
                    if day >= dt.date(2026, 9, 14):  # 일봉에는 애프터마켓이 섞였다
                        h, c, tv = h * 1.02, c * 1.01, tv * 1.3
                daily_rows.append((code, day, o, h, low, c, tv))
        self.daily = pd.DataFrame(
            daily_rows, columns=["code", "date", "open", "high", "low", "close", "trade_value"]
        )
        self.stage1_rows = self._judgments(rng, _weekdays(*STAGE1_DAYS)) + [
            _forced(SEAM[0], SEAM[1]),
            _forced(NO_SESSION_CODE, dt.date(2026, 9, 15)),
            _forced(NO_MINUTES_CODE, dt.date(2026, 8, 19)),
            _forced(UNLISTED_CODE, dt.date(2026, 8, 18)),
        ]
        self.stage2_rows = self._judgments(rng, _weekdays(*STAGE2_DAYS)) + [
            _forced(NO_SESSION_CODE, dt.date(2026, 9, 17)),
            _forced(UNLISTED_CODE, dt.date(2026, 9, 18)),
        ]
        self.queries: Counter[str] = Counter()

    @staticmethod
    def _minute_bars(rng: np.random.Generator, start_px: float) -> np.ndarray:
        """09:00~15:00 분봉 361개 (분, 시가, 고가, 저가, 종가, 거래량)."""
        n = 361
        close = np.round(start_px * np.cumprod(1 + rng.normal(0, 0.004, n)) / 10) * 10.0
        open_ = np.concatenate(([start_px], close[:-1]))
        gaps = rng.random(n) < 0.04  # 직전 종가와 떨어져 여는 봉 — 갭 손절이 나오게
        gaps[0] = False
        open_[gaps] = (
            np.round(open_[gaps] * (1 + rng.normal(0, 0.012, int(gaps.sum()))) / 10) * 10.0
        )
        wick = np.round(np.abs(rng.normal(0, 0.004, (2, n))) * close / 10) * 10.0
        high = np.maximum(open_, close) + wick[0]
        low = np.minimum(open_, close) - wick[1]
        volume = np.floor(rng.lognormal(6.0, 0.6, n))
        spikes = rng.random(n) < 0.03
        volume[spikes] *= 40
        bars = np.column_stack([np.arange(n, dtype=float), open_, high, low, close, volume])
        return bars

    def _judgments(self, rng: np.random.Generator, days: list[dt.date]) -> list[dict]:
        rows = []
        pool = [*self.codes, UNLISTED_CODE]
        for day in days:
            picked = rng.choice(pool, size=13, replace=False)
            for code in [*picked, picked[0], picked[1]]:  # 같은 (종목, 날짜) 중복 두 건
                minute = int(rng.integers(8 * 60 + 30, 14 * 60 + 50))
                at = dt.datetime.combine(day, dt.time(minute // 60, minute % 60)) + dt.timedelta(
                    seconds=int(rng.integers(0, 60))
                )
                rows.append(
                    {
                        "code": str(code),
                        "day": day,
                        "at": at.isoformat() + "+09:00",
                        "direction": int(rng.choice([-1, 0, 1], p=[0.2, 0.25, 0.55])),
                        "persistence": str(rng.choice(["one_off", "multi_quarter", "structural"])),
                        "reports_price_move": bool(rng.random() < 0.2),
                    }
                )
        return rows

    # ---- 판정 파일

    def write_judgments(self, repo: Path) -> None:
        def v2(r: dict) -> dict:
            return {
                "sentiment_direction": r["direction"],
                "persistence": r["persistence"],
                "reports_price_move": r["reports_price_move"],
            }

        master = repo / "data/eval/prompt_v3/master.jsonl"
        master.parent.mkdir(parents=True)
        lines = [
            json.dumps(
                {
                    "code": r["code"],
                    "day": r["day"].isoformat(),
                    "market": self.market.get(r["code"]),
                    "decide_at": r["at"],
                    "v2": v2(r),
                },
                ensure_ascii=False,
            )
            for r in self.stage1_rows
        ]
        lines.append(json.dumps({"code": "000010", "day": "2026-08-20", "decide_at": None}))
        lines.append(
            json.dumps({"code": "000010", "day": "2026-08-20", "decide_at": "x", "v2": {}})
        )
        master.write_text("\n".join(lines) + "\n", encoding="utf-8")

        paper = repo / "data/news_judgments_paper"
        paper.mkdir(parents=True)
        by_day: dict[dt.date, list[str]] = {}
        for i, r in enumerate(self.stage2_rows):
            row = {"key": f"k{i}", "ticker": r["code"], "judged_at": r["at"], "v2": v2(r)}
            by_day.setdefault(r["day"], []).append(json.dumps(row, ensure_ascii=False))
        for day, rows in by_day.items():
            # 같은 key 의 늦은 판정 한 건과 깨진 줄 — load_stage2 가 이른 쪽만 쓴다.
            late = json.loads(rows[0])
            late["judged_at"] = late["judged_at"].replace("+09:00", ".500000+09:00")
            late["v2"]["sentiment_direction"] = -late["v2"]["sentiment_direction"]
            text = "\n".join([*rows, json.dumps(late), "{broken"]) + "\n"
            (paper / f"{day.isoformat()}.jsonl").write_text(text, encoding="utf-8")

    # ---- DB 흉내

    def read_sql(self, sql: str, con: object, params: tuple | None = None) -> pd.DataFrame:
        del con
        if "from stocks" in sql:
            self.queries["stocks"] += 1
            return pd.DataFrame({"code": list(self.market), "market": list(self.market.values())})
        first, last = params[0], params[1]
        if "FROM daily_bars" in sql:
            self.queries["daily_bars"] += 1
            d = self.daily
            return d[(d["date"] >= first) & (d["date"] <= last)].reset_index(drop=True)
        if "FROM minute_bars" in sql:  # krx_session.regular_session_bars (last 는 다음 날 0시)
            self.queries["minute_bars_session"] += 1
            rows = [
                (c, day, b[:, 2].max(), b[:, 3].min(), b[-1, 4], (b[:, 4] * b[:, 5]).sum() / 1e6)
                for (c, day), b in self.minutes.items()
                if first <= day < last and c != NO_SESSION_CODE
            ]
            return pd.DataFrame(
                rows, columns=["code", "date", "high", "low", "close", "trade_value"]
            )
        raise AssertionError(f"예상하지 못한 조회: {sql}")

    def cursor(self) -> _Cursor:
        return _Cursor(self)


class _Cursor:
    def __init__(self, db: SyntheticMarket) -> None:
        self.db = db
        self.rows: list[tuple] = []

    def execute(self, sql: str, params: tuple) -> None:
        if "from minute_bars" in sql:
            self.db.queries["minute_bars_day"] += 1
            codes, lo, _hi = params
            with_volume = "volume" in sql
            self.rows = []
            for code in codes:
                bars = self.db.minutes.get((code, lo.date()))
                if bars is None:
                    continue
                for m, o, h, low, c, v in bars.tolist():
                    ts = lo + dt.timedelta(minutes=int(m))
                    self.rows.append(
                        (code, ts, o, h, low, c, v) if with_volume else (code, ts, o, h, low, c)
                    )
        elif "from ticks" in sql:
            self.db.queries["ticks"] += 1
            code, t0, _t1 = params
            minute = t0.hour * 60 + t0.minute - 540
            total = 1000 + minute
            # 짝수 분은 매수 주도 70%, 홀수 분은 40%, 5분마다 한 번은 ticks 가 없다.
            buy = total * (0.7 if minute % 2 == 0 else 0.4)
            self.rows = [(None, None)] if minute % 5 == 0 else [(buy, total)]
        else:
            raise AssertionError(f"예상하지 못한 조회: {sql}")

    def fetchall(self) -> list[tuple]:
        return self.rows

    def fetchone(self) -> tuple:
        return self.rows[0]


@pytest.fixture(scope="module")
def synthetic() -> SyntheticMarket:
    return SyntheticMarket()


def run_measurer(module, stage: int, db: SyntheticMarket, tmp_path: Path, monkeypatch) -> Path:  # noqa: ANN001
    """`module.run` 을 합성 입력으로 돌리고 산출물 폴더를 돌려준다."""
    import psycopg2

    repo = tmp_path / "daytrade-it"
    if not repo.exists():
        db.write_judgments(repo)
    for mod in (rr_entry_filter, volume_entry):
        monkeypatch.setattr(mod, "REPO", repo)
    monkeypatch.setattr(psycopg2, "connect", lambda *_a, **_k: db)
    monkeypatch.setattr(pd, "read_sql", db.read_sql)
    out = tmp_path / f"{module.__name__}_stage{stage}"
    module.run(argparse.Namespace(stage=stage, out=str(out), db_env=str(tmp_path / "no.env")))
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


#: 거래 CSV 의 sha256. 결과 JSON 은 golden/ 에 원문으로 둔다.
TRADES_SHA256 = {
    "rr_entry_filter_stage1": "a607b666bd3f8e47a6354cad281d4161ef6490c03dc7527a3b90e81ef2edb007",  # pragma: allowlist secret
    "rr_entry_filter_stage2": "7afb8946bc2d1b6701f34f0f9b97532bd8d253b132f85fd583a008ff41d7f82b",  # pragma: allowlist secret
    "volume_entry_stage1": "0ae67419a88a36cb060aba1b4c2173042f7eb857ceb45205573d33b283c2393f",  # pragma: allowlist secret
    "volume_entry_stage2": "3fec74c24f44c8ac476fec26c43055a2611cd28277b09b9231a797d8a19874ba",  # pragma: allowlist secret
}


@pytest.mark.parametrize("stage", [1, 2])
@pytest.mark.parametrize("module", [rr_entry_filter, volume_entry], ids=lambda m: m.__name__)
def test_run_outputs_are_byte_identical(module, stage, synthetic, tmp_path, monkeypatch, capsys):  # noqa: ANN001
    monkeypatch.setenv("KR_QUANT_DB", "postgresql://synthetic")
    out = run_measurer(module, stage, synthetic, tmp_path, monkeypatch)
    capsys.readouterr()

    result = out / f"result_stage{stage}.json"
    golden = GOLDEN / f"{module.__name__}_stage{stage}.result.json"
    got = json.loads(result.read_text(encoding="utf-8"))
    assert got == json.loads(golden.read_text(encoding="utf-8"))
    # golden 파일은 끝에 줄바꿈이 하나 더 있다(end-of-file-fixer).
    assert result.read_text(encoding="utf-8") + "\n" == golden.read_text(encoding="utf-8")
    assert _sha(out / f"trades_stage{stage}.csv") == TRADES_SHA256[golden.name.split(".")[0]]

    # 합성 입력이 모든 갈래를 실제로 지나는지 — 빈 결과를 고정해 두면 고정한 것이 없다.
    counts = got["counts"]
    miss = "no_setup" if module is rr_entry_filter else "no_trigger"
    assert counts["pos"]["trades"] > 0 and counts["null"]["trades"] > 0
    assert counts["pos"]["no_data"] > 0 and counts["pos"][miss] > 0
    if stage == 1:
        assert counts["pos"]["seam"] > 0
        assert got["verdict"]["result"] in ("PASS", "REJECT")
        assert got["news_alpha_vs_null"]["ci"][0] < got["news_alpha_vs_null"]["ci"][1]
