"""UnitOfWork.__aexit__: the session is closed even when the rollback itself fails."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from daytrade_it.infrastructure.persistence.unit_of_work import UnitOfWork


class _DeadSession:
    def __init__(self) -> None:
        self.closed = False

    async def rollback(self) -> None:
        raise ConnectionError("server closed the connection")

    async def close(self) -> None:
        self.closed = True


async def test_session_is_closed_when_rollback_raises() -> None:
    session = _DeadSession()
    uow = UnitOfWork(SimpleNamespace(session_factory=lambda: session))  # type: ignore[arg-type]
    with pytest.raises(ConnectionError):
        async with uow:
            raise RuntimeError("query failed")
    assert session.closed
