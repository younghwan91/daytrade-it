"""판정이 계속 실패하면 신규 진입을 멈춘다.

09-16: 크레딧이 떨어져 09:07~14:58 동안 86 건이 실패했는데도 데몬은 조용히
계속 돌았다. 그날 판정 기록은 20 건(09:00~09:32)뿐이고 나머지 여섯 시간은
근거 없이 매매했다. 아무도 장이 끝날 때까지 몰랐다.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
import scripts.news_signal_poller as poller


class TestScoringFailureGuard:
    def test_limit_is_reachable_and_small_enough_to_catch_a_dead_session(self) -> None:
        """한 번의 일시 오류로 하루를 날리지 않되, 장 초반에 잡힐 만큼 작다."""
        assert 1 < poller.SCORING_FAILURE_LIMIT <= 20


class TestTickPinRotation:
    """핀은 시간으로 자른다. 매일 새로 쓰고, TTL 이 지나면 실제로 빠진다.

    09-17 에 70 개를 덧붙였더니 09-18 에는 그 70 개가 구독 자리를 잡고 있어
    새 뉴스 종목이 못 들어갔다 -- 판정 이후 호가 커버리지 31% -> 23%.
    넣는 코드만 있고 빼는 코드가 없으면 기능이 스스로를 막는다.
    """

    @pytest.fixture(autouse=True)
    def _isolate(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(poller, "TICK_PIN_PATH", tmp_path / "pins.txt")
        monkeypatch.setattr(poller, "_pinned_codes", {})
        monkeypatch.setattr(poller, "_pin_day", None)
        # 장중으로 시계를 고정한다 -- 실제 시계를 쓰면 15:30(TICK_PIN_HELD_UNTIL) 뒤에는 만료가 이미
        # 지난 시각이라 핀이 바로 빠져 테스트가 장 마감 후에만 깨졌다(2026-10-12 ci-local 에서 발견).
        intraday = dt.datetime.combine(dt.date.today(), dt.time(11, 0), tzinfo=poller.KST)

        class _Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):  # type: ignore[override]
                return intraday if tz is not None else intraday.replace(tzinfo=None)

        monkeypatch.setattr(poller.dt, "datetime", _Clock)

    @staticmethod
    def _kept() -> list[str]:
        return [
            line
            for line in poller.TICK_PIN_PATH.read_text(encoding="utf-8").splitlines()
            if not line.startswith("#")
        ]

    def test_expired_pin_is_dropped(self) -> None:
        """TTL 이 지나면 새 판정이 없어도 자리를 내놓는다."""
        poller._pin_for_tick_collection("005930")
        assert self._kept() == ["005930"]
        poller._pinned_codes["005930"] = dt.datetime.now(poller.KST) - dt.timedelta(minutes=1)
        poller._sweep_tick_pins()
        assert self._kept() == []

    def test_held_lasts_until_the_close(self) -> None:
        """보유 종목은 종가까지 -- 청산 판단에 쓰는 유일한 자리다."""
        poller._pin_for_tick_collection("000660", held=True)
        assert poller._pinned_codes["000660"].time() == poller.TICK_PIN_HELD_UNTIL

    def test_candidate_repin_never_shortens_a_held_pin(self) -> None:
        """후보로 다시 들어와도 보유분 만료가 당겨지면 안 된다."""
        poller._pin_for_tick_collection("000660", held=True)
        poller._pin_for_tick_collection("000660")
        assert poller._pinned_codes["000660"].time() == poller.TICK_PIN_HELD_UNTIL

    def test_new_day_clears(self) -> None:
        poller._pinned_codes["005930"] = dt.datetime.now(poller.KST) + dt.timedelta(hours=1)
        poller._pin_day = dt.date(2020, 1, 1)
        poller._pin_for_tick_collection("000660")
        assert self._kept() == ["000660"]  # 어제 종목은 오늘 자리를 막지 않는다

    def test_ttl_matches_the_measured_concurrent_demand(self) -> None:
        """실측: 30분 13~14 종목, 60분 19~24, 120분 33~39. 상한 100 을 혼자 안 먹는다."""
        assert dt.timedelta(minutes=15) <= poller.TICK_PIN_TTL <= dt.timedelta(minutes=120)
        assert 0 < poller.TICK_PIN_MAX <= 50


class TestPreMarketPinCohort:
    """장전 판정 종목은 매수 여부와 무관하게 핀한다 -- 표본이 판정 결과에 조건부가 되지 않게."""

    def test_cutoff_is_just_after_the_open(self) -> None:
        assert dt.time(9, 0) <= poller.PRE_MARKET_PIN_UNTIL <= dt.time(9, 10)

    def test_cohort_fits_under_the_cap(self) -> None:
        """실측 장전 판정 12~23 종목/일 + 장중 매수 핀이 상한 30 안에 든다."""
        assert poller.TICK_PIN_MAX >= 23

    def test_pin_happens_before_the_buy_only_return(self) -> None:
        """핀 호출이 `if not sentiment.is_bullish: return` 보다 앞에 있어야 비매수 판정도 핀된다."""
        src = Path(poller.__file__).read_text(encoding="utf-8")
        pin = src.index("PRE_MARKET_PIN_UNTIL:\n        _pin_for_tick_collection(ticker.value)")
        bullish_return = src.index("if not sentiment.is_bullish:\n        return")
        assert pin < bullish_return
