"""Ledger rows written by the AutoTrader scenarios match `ledger_schema` exactly.

The scenarios are the existing `test_auto_trader` tests (run again here on their own
tmp dirs) plus a few that reach the events those tests never write. Every row must
validate strictly against its event's payload TypedDict and carry exactly the
schema's keys in the schema's order, and every event the schema lists must appear.
"""

import json
from collections.abc import Awaitable, Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from daytrade_it.application.trading import auto_trader
from daytrade_it.application.trading.auto_trader import AutoTrader
from daytrade_it.application.trading.ledger_schema import (
    LEDGER_HEADER_KEYS,
    LEDGER_PAYLOAD_SCHEMAS,
    LedgerHeader,
    ledger_row_keys,
)
from daytrade_it.shared.errors import OrderRejectedError
from tests.unit.application.trading import test_auto_trader as scenarios

Scenario = Callable[[Path], Awaitable[None]]


@pytest.fixture(autouse=True)
def _no_kill_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Same isolation as test_auto_trader's autouse fixture.
    from daytrade_it.interfaces.mcp import tools

    monkeypatch.setattr(tools, "_KILL_SWITCH_PATH", tmp_path / "no_such_live_STOP")
    monkeypatch.setattr(auto_trader, "_disclosure_blocks", lambda _ticker: False)


# --- scenarios for events the existing tests never write ------------------------------


async def _entry_refused_by_kill_switch(tmp_path: Path) -> None:
    from daytrade_it.interfaces.mcp import tools

    broker, clock = scenarios.FakeBroker(), scenarios.Clock("10:00")
    tools._KILL_SWITCH_PATH.touch()
    await scenarios._trader(tmp_path, broker, clock).enter(scenarios._signal())


async def _exit_failed_at_the_broker(tmp_path: Path) -> None:
    broker, clock = scenarios.FakeBroker(), scenarios.Clock("10:00")
    trader = scenarios._trader(tmp_path, broker, clock)
    await trader.enter(scenarios._signal())
    broker.fill("0000001", "005930")
    broker.place_error = OrderRejectedError(message="rejected", broker_name="fake", symbol="005930")
    clock.now = clock.now.replace(hour=15, minute=10)
    trader.manage()


async def _exit_dry_run_after_a_restart(tmp_path: Path) -> None:
    broker, clock = scenarios.FakeBroker(), scenarios.Clock("10:00")
    await scenarios._trader(tmp_path, broker, clock).enter(scenarios._signal())
    broker.fill("0000001", "005930")
    clock.now = clock.now.replace(hour=15, minute=10)
    scenarios._trader(tmp_path, broker, clock, live=False).manage()


async def _add_on_dry_run_after_a_restart(tmp_path: Path) -> None:
    broker = scenarios.FakeBroker()
    _, clock = await scenarios._held_from_0901(tmp_path, broker, scenarios._PYRAMID)
    broker.bars = {"005930": scenarios._rising()}
    clock.now = clock.now.replace(minute=26)
    dry = AutoTrader(
        broker, tmp_path / "ledger", live=False, clock=clock, limits=scenarios._PYRAMID
    )
    dry.manage()


async def _add_on_failed_at_the_broker(tmp_path: Path) -> None:
    broker = scenarios.FakeBroker()
    trader, clock = await scenarios._held_from_0901(tmp_path, broker, scenarios._PYRAMID)
    broker.bars = {"005930": scenarios._rising()}
    broker.place_error = OrderRejectedError(message="rejected", broker_name="fake", symbol="005930")
    clock.now = clock.now.replace(minute=26)
    trader.manage()


SCENARIOS: list[Scenario] = [
    scenarios.test_live_entry_is_one_share_limit_at_ask,
    scenarios.test_dry_run_places_nothing,
    scenarios.test_refusal_and_broker_error_do_not_raise,
    scenarios.test_entry_read_failed_scenario,
    scenarios.test_stale_entry_order_is_cancelled_after_ttl,
    scenarios.test_flatten_never_sells_user_shares_of_an_unfilled_entry,
    scenarios.test_exit_retries_after_delay_and_not_every_tick,
    scenarios.test_flatten_starts_at_1500_and_retries_every_minute_with_deeper_limits,
    scenarios.test_leftover_position_at_shutdown_is_recorded,
    scenarios.test_entry_fill_is_recorded_with_broker_avg_price,
    scenarios.test_exit_fill_is_recorded_and_polling_stops,
    scenarios.test_vanished_exit_order_is_resolved_without_a_fill_row,
    scenarios.test_vwap_break_after_gain_sells_before_the_close,
    scenarios.test_add_on_fill_is_recorded,
    scenarios.test_unfilled_add_on_is_cancelled_and_original_share_still_sold,
    scenarios.test_vwap_exit_cancels_pending_add_on_first,
    _entry_refused_by_kill_switch,
    _exit_failed_at_the_broker,
    _exit_dry_run_after_a_restart,
    _add_on_dry_run_after_a_restart,
    _add_on_failed_at_the_broker,
]

_HEADER = TypeAdapter(LedgerHeader)
_PAYLOADS = {event: TypeAdapter(schema) for event, schema in LEDGER_PAYLOAD_SCHEMAS.items()}


def _ledger_rows(root: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for path in sorted((root / "ledger").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _check_row(row: dict[str, Any]) -> None:
    event = row["event"]
    assert event in LEDGER_PAYLOAD_SCHEMAS, f"unknown ledger event {event!r}"
    assert tuple(row) == ledger_row_keys(event), f"{event}: keys or key order drifted"
    _HEADER.validate_python({k: row[k] for k in LEDGER_HEADER_KEYS}, strict=True)
    payload = {k: v for k, v in row.items() if k not in LEDGER_HEADER_KEYS}
    _PAYLOADS[event].validate_python(payload, strict=True)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.__name__)
async def test_scenario_rows_match_the_schema(scenario: Scenario, tmp_path: Path) -> None:
    await scenario(tmp_path)
    rows = _ledger_rows(tmp_path)
    assert rows, "the scenario wrote no ledger rows"
    for row in rows:
        _check_row(row)


async def test_every_schema_event_is_written_by_some_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from daytrade_it.interfaces.mcp import tools

    seen: set[str] = set()
    for i, scenario in enumerate(SCENARIOS):
        root = tmp_path / f"s{i}"
        root.mkdir()
        monkeypatch.setattr(tools, "_KILL_SWITCH_PATH", root / "no_such_live_STOP")
        await scenario(root)
        seen |= {row["event"] for row in _ledger_rows(root)}
    assert seen == set(LEDGER_PAYLOAD_SCHEMAS)


def test_schema_rejects_a_drifted_row() -> None:
    row = {
        "ts": "2026-09-14T10:00:00+09:00",
        "event": "entry_submitted",
        "live": True,
        "ticker": "005930",
        "order_id": "0000001",
        "limit": "70100",
        "quantity": 1,
        "signal_id": "00000000-0000-0000-0000-000000000000",
    }
    _check_row(row)
    with pytest.raises(AssertionError):
        _check_row({**row, "extra": 1})
    with pytest.raises(AssertionError):
        _check_row({k: v for k, v in row.items() if k != "limit"})
    with pytest.raises(ValidationError):
        _check_row({**row, "limit": Decimal("70100")})
    with pytest.raises(ValidationError):
        _check_row({**row, "quantity": "1"})
