"""anthropic_client transient-error retries (issue #18).

429/529/5xx, timeouts and network errors are retried a bounded number of times
within a wall-clock budget; every other status raises at once. The HTTP layer is
an `httpx.MockTransport` and time is a fake clock -- nothing sleeps or reaches the
network.
"""

import json
from collections.abc import Callable

import httpx
import pytest

from daytrade_it.infrastructure.external import anthropic_client as ac
from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    AnthropicClient,
    is_retryable_status,
    retry_delay,
)

_VALID = {
    "subject": "main",
    "reports_price_move": False,
    "material_type": "수주",
    "persistence": "multi_quarter",
    "specificity": 3,
    "freshness": "new",
    "surprise": 1,
    "sentiment_direction": 1,
    "sentiment_strength": 2,
    "scale_vs_size": "medium",
}
_BODY = "기사 본문 비밀 문구"


def _ok() -> httpx.Response:
    text = json.dumps(_VALID, ensure_ascii=False)
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})


def _status(code: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(code, json={"type": "error"}, headers=headers)


class FakeTime:
    """Monotonic clock that only moves when slept on or advanced by a handler."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def _client(
    handler: Callable[[httpx.Request], httpx.Response],
    fake: FakeTime,
    jitter: float = 0.0,
) -> AnthropicClient:
    client = AnthropicClient(
        api_key="test-key",  # pragma: allowlist secret
        sleep=fake.sleep,
        clock=fake.clock,
        jitter=lambda: jitter,
    )
    await client.close()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


async def _score(client: AnthropicClient):  # noqa: ANN202
    async with client:
        return await client.score_article(
            code="005930",
            name="삼성전자",
            market="KOSPI",
            sector="반도체",
            title="t",
            body=_BODY,
            category=None,
        )


def _scripted(*replies: httpx.Response | Exception, advance: float = 0.0, fake: FakeTime):
    """Handler answering `replies` in order; each request takes `advance` seconds."""
    queue = list(replies)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        fake.now += advance
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return handler, requests


# --- classification and delay ------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504, 529, 599])
def test_transient_statuses_are_retryable(status: int) -> None:
    assert is_retryable_status(status)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 408, 413, 422, 501, 505, 200, 302])
def test_other_statuses_are_not_retryable(status: int) -> None:
    assert not is_retryable_status(status)


def test_backoff_doubles_with_equal_jitter_and_is_capped() -> None:
    assert retry_delay(1, None, 0.0) == pytest.approx(0.5)
    assert retry_delay(1, None, 0.999) == pytest.approx(0.9995)
    assert retry_delay(2, None, 0.0) == pytest.approx(1.0)
    assert retry_delay(10, None, 0.999) <= ac._BACKOFF_CAP_S


def test_retry_after_is_honored_but_capped() -> None:
    assert retry_delay(1, "2", 0.5) == pytest.approx(2.0)
    assert retry_delay(1, "3600", 0.5) == pytest.approx(ac._RETRY_AFTER_CAP_S)


@pytest.mark.parametrize("header", ["Wed, 21 Oct 2015 07:28:00 GMT", "-1", "nan", "inf", ""])
def test_unusable_retry_after_falls_back_to_backoff(header: str) -> None:
    assert retry_delay(1, header, 0.0) == pytest.approx(0.5)


# --- AnthropicClient ---------------------------------------------------------


async def test_529_then_200_succeeds_after_one_retry() -> None:
    fake = FakeTime()
    handler, requests = _scripted(_status(529), _ok(), fake=fake)
    features = await _score(await _client(handler, fake))
    assert features.subject == "main"
    assert len(requests) == 2
    assert fake.sleeps == [pytest.approx(0.5)]


async def test_retry_resends_the_identical_request() -> None:
    fake = FakeTime()
    handler, requests = _scripted(_status(503), _ok(), fake=fake)
    await _score(await _client(handler, fake))
    first, second = (json.loads(r.content) for r in requests)
    assert first == second
    assert first["model"] == DEFAULT_MODEL == "claude-haiku-5-5"
    assert first["thinking"] == {"type": "disabled"}
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "temperature" not in first


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413])
async def test_client_error_is_not_retried(status: int) -> None:
    fake = FakeTime()
    handler, requests = _scripted(_status(status), _ok(), fake=fake)
    with pytest.raises(httpx.HTTPStatusError) as info:
        await _score(await _client(handler, fake))
    assert info.value.response.status_code == status
    assert len(requests) == 1
    assert fake.sleeps == []


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("timed out"),
        httpx.ConnectTimeout("timed out"),
        httpx.ConnectError("refused"),
        httpx.ReadError("reset"),
        httpx.RemoteProtocolError("server disconnected"),
    ],
)
async def test_timeout_and_network_errors_are_retried(error: Exception) -> None:
    fake = FakeTime()
    handler, requests = _scripted(error, _ok(), fake=fake)
    features = await _score(await _client(handler, fake))
    assert features.subject == "main"
    assert len(requests) == 2


async def test_configuration_transport_error_is_not_retried() -> None:
    fake = FakeTime()
    handler, requests = _scripted(httpx.UnsupportedProtocol("ftp"), _ok(), fake=fake)
    with pytest.raises(httpx.UnsupportedProtocol):
        await _score(await _client(handler, fake))
    assert len(requests) == 1


async def test_exhausted_retries_raise_the_last_status_error() -> None:
    """Same exception type as before the retry existed: the poller counts it once."""
    fake = FakeTime()
    handler, requests = _scripted(_status(529), _status(529), _status(529), _ok(), fake=fake)
    with pytest.raises(httpx.HTTPStatusError) as info:
        await _score(await _client(handler, fake))
    assert info.value.response.status_code == 529
    assert len(requests) == ac._HTTP_MAX_ATTEMPTS == 3
    assert fake.sleeps == [pytest.approx(0.5), pytest.approx(1.0)]


async def test_exhausted_timeouts_raise_the_last_timeout() -> None:
    fake = FakeTime()
    handler, requests = _scripted(*(httpx.ReadTimeout("timed out") for _ in range(3)), fake=fake)
    with pytest.raises(httpx.ReadTimeout):
        await _score(await _client(handler, fake))
    assert len(requests) == 3


async def test_retry_after_is_honored_and_capped_on_the_wire() -> None:
    fake = FakeTime()
    handler, requests = _scripted(
        _status(429, {"retry-after": "2"}),
        _status(429, {"retry-after": "600"}),
        _ok(),
        fake=fake,
    )
    features = await _score(await _client(handler, fake))
    assert features.subject == "main"
    assert len(requests) == 3
    assert fake.sleeps == [pytest.approx(2.0), pytest.approx(ac._RETRY_AFTER_CAP_S)]


async def test_total_wall_clock_budget_stops_retries() -> None:
    """Each 503 takes 15 s: the second failure (30.5 s in) leaves no budget for a third try."""
    fake = FakeTime()
    handler, requests = _scripted(_status(503), _status(503), _ok(), advance=15.0, fake=fake)
    with pytest.raises(httpx.HTTPStatusError):
        await _score(await _client(handler, fake))
    assert len(requests) == 2
    assert fake.sleeps == [pytest.approx(0.5)]


async def test_a_full_timeout_alone_spends_the_budget() -> None:
    """A request that hangs to the 30 s client timeout is raised without a retry."""
    fake = FakeTime()
    handler, requests = _scripted(
        httpx.ReadTimeout("timed out"), _ok(), advance=ac._HTTP_TIMEOUT_S, fake=fake
    )
    with pytest.raises(httpx.ReadTimeout):
        await _score(await _client(handler, fake))
    assert len(requests) == 1
    assert fake.sleeps == []


async def test_retry_wait_never_exceeds_the_budget() -> None:
    fake = FakeTime()
    handler, requests = _scripted(
        *(_status(529, {"retry-after": "600"}) for _ in range(3)), advance=4.0, fake=fake
    )
    with pytest.raises(httpx.HTTPStatusError):
        await _score(await _client(handler, fake))
    assert fake.now - 1000.0 <= ac._HTTP_RETRY_BUDGET_S + 4.0  # + the last request itself
    assert all(s <= ac._RETRY_AFTER_CAP_S for s in fake.sleeps)


async def test_retry_log_has_status_and_attempt_but_no_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records: list[tuple[str, dict[str, object]]] = []

    class _Recorder:
        def warning(self, event: str, **kw: object) -> None:
            records.append((event, kw))

    monkeypatch.setattr(ac, "logger", _Recorder())
    fake = FakeTime()
    handler, _ = _scripted(_status(529), _status(529), _status(529), fake=fake)
    with pytest.raises(httpx.HTTPStatusError):
        await _score(await _client(handler, fake))

    retries = [kw for event, kw in records if event.endswith("retrying")]
    assert [(kw["status"], kw["attempt"]) for kw in retries] == [(529, 1), (529, 2)]
    [give_up] = [kw for event, kw in records if event.endswith("giving up")]
    assert give_up["reason"] == "attempts"
    dumped = repr(records)
    assert "test-key" not in dumped
    assert _BODY not in dumped
