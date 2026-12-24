"""
Pytest Configuration and Fixtures
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture
def sample_ticker() -> str:
    """Sample ticker symbol for testing."""
    return "AAPL"


@pytest.fixture
def sample_news_content() -> dict:
    """Sample news article content."""
    return {
        "title": "Apple Reports Record Quarterly Revenue",
        "content": "Apple Inc. announced record quarterly revenue today...",
        "source": "Reuters",
        "published_at": "2024-01-15T10:30:00Z",
    }


@pytest.fixture
def sample_price_data() -> dict:
    """Sample price data."""
    return {
        "open": 185.50,
        "high": 188.25,
        "low": 184.75,
        "close": 187.50,
        "volume": 45000000,
    }


@pytest.fixture(autouse=True)
def _isolate_operating_files(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """운영 파일이 테스트 결과를 바꾸지도, 테스트가 운영 파일을 바꾸지도 못하게 한다.

    킬 스위치: 운영자가 매매를 멈춰 두면 주문 경로 테스트 11 개가 "kill switch
    active" 로 무더기로 깨졌다. 스위치가 켜져 있느냐는 운영 상태이지 테스트 입력이
    아니다. 스위치 동작 자체를 확인하는 테스트는 각자 경로를 monkeypatch 한다.

    틱 핀: `TICK_PIN_PATH` 는 scalp-it 수집기가 읽는 실제 파일이다. 08:45 프리오픈이
    전체 테스트를 돌리면서 매일 그 파일을 "005930" 한 줄로 덮어썼다.

    폴러는 테스트에서 두 이름(`scripts.news_signal_poller`, `news_signal_poller`)으로
    import 돼 모듈 객체가 둘이다. 둘 다 바꿔야 한다.
    """
    import news_signal_poller as poller_top
    import scripts.news_signal_poller as poller

    from daytrade_it.interfaces.mcp import tools

    root = tmp_path_factory.mktemp("operating")
    path = root / "live_STOP"
    monkeypatch.setattr(tools, "_KILL_SWITCH_PATH", path)
    # `_run_locked` assigns this global; setting it here restores it after the test.
    monkeypatch.setattr(tools, "_DART_DB_PATH", tools._DART_DB_PATH)
    for module in (poller, poller_top):
        monkeypatch.setattr(module, "KILL_SWITCH_PATH", path)
        monkeypatch.setattr(module, "PAPER_KILL_SWITCH_PATH", root / "paper_STOP")
        monkeypatch.setattr(module, "TICK_PIN_PATH", root / "collect_pins_extra.txt")
        monkeypatch.setattr(module, "_pinned_codes", {})
    return path
