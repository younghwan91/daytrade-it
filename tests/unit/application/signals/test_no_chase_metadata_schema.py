"""No-chase signal metadata from the entry-filter scenarios matches `NoChaseMetadata`."""

import pytest
from pydantic import TypeAdapter

from daytrade_it.application.signals.entry_filter import NoChaseMetadata
from tests.unit.application.signals import test_entry_filter as scenarios

_ADAPTER = TypeAdapter(NoChaseMetadata)


@pytest.mark.parametrize(
    "bid, ask, prev_close, db_kw",
    [
        ("70000", "70100", 70000.0, {}),  # regular-session close
        ("70000", "70100", 70000.0, {"regular": None}),  # daily-close fallback
        ("71700", "71800", 70000.0, {}),  # +2.5%, still confirms
    ],
)
def test_metadata_matches_the_schema(
    bid: str, ask: str, prev_close: float, db_kw: dict[str, object]
) -> None:
    signal, _ = scenarios._run(bid, ask, prev_close, **db_kw)
    assert signal is not None
    assert tuple(signal.metadata) == tuple(NoChaseMetadata.__annotations__)
    _ADAPTER.validate_python(signal.metadata, strict=True)
