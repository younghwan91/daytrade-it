"""In-memory fake of the Message Batches endpoints for tests (an ``httpx.MockTransport``).

Nothing reaches the network. Each ``create`` gets a new id ``msgbatch_<n>``; a batch ends
after ``polls_before_end`` status reads, and its results file comes from ``answer``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

from daytrade_it.infrastructure.external.anthropic_batch import BATCHES_URL, MessageBatchesAPI

RESULTS_HOST = "https://results.invalid"


def succeeded(text: str, usage: dict[str, Any] | None = None) -> dict[str, Any]:
    """A ``succeeded`` result whose message has one text block (and ``usage`` if given)."""
    message: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if usage is not None:
        message["usage"] = usage
    return {"type": "succeeded", "message": message}


class FakeBatchServer:
    """Records every request; ``answer(request_entry)`` gives that item's result object.

    ``answer`` may return None to leave the item out of the results file.
    """

    def __init__(
        self,
        answer: Callable[[dict[str, Any]], dict[str, Any] | None],
        *,
        polls_before_end: int = 0,
        create_status: int = 200,
        retrieve_errors: int = 0,
        reverse_results: bool = True,
        archived: bool = False,
    ) -> None:
        self.archived = archived  # ended long ago: the server no longer has the results
        self.answer = answer
        self.polls_before_end = polls_before_end
        self.create_status = create_status
        self.retrieve_errors = retrieve_errors
        self.reverse_results = reverse_results
        self.creates: list[dict[str, Any]] = []
        self.batches: dict[str, list[dict[str, Any]]] = {}
        self.retrieves: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def add_batch(self, batch_id: str, entries: list[dict[str, Any]]) -> None:
        """Pretend an earlier run created ``batch_id`` with these request entries."""
        self.batches[batch_id] = entries

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if request.method == "POST" and url == BATCHES_URL:
            body = json.loads(request.content)
            self.creates.append(body)
            if self.create_status != 200:
                return httpx.Response(self.create_status, json={"error": "boom"})
            batch_id = f"msgbatch_{len(self.creates)}"
            self.batches[batch_id] = body["requests"]
            return httpx.Response(200, json={"id": batch_id, "processing_status": "in_progress"})
        if request.method == "GET" and url.startswith(BATCHES_URL + "/"):
            batch_id = url.removeprefix(BATCHES_URL + "/")
            if batch_id not in self.batches:
                return httpx.Response(404, json={"error": "not found"})
            if self.retrieve_errors > 0:
                self.retrieve_errors -= 1
                return httpx.Response(503, json={"error": "overloaded"})
            self.retrieves[batch_id] = self.retrieves.get(batch_id, 0) + 1
            ended = self.retrieves[batch_id] > self.polls_before_end
            return httpx.Response(
                200,
                json={
                    "id": batch_id,
                    "processing_status": "ended" if ended else "in_progress",
                    "results_url": (
                        f"{RESULTS_HOST}/{batch_id}" if ended and not self.archived else None
                    ),
                    "archived_at": "2026-12-01T00:00:00Z" if self.archived else None,
                },
            )
        if request.method == "GET" and url.startswith(RESULTS_HOST + "/"):
            batch_id = url.removeprefix(RESULTS_HOST + "/")
            lines = []
            for entry in self.batches[batch_id]:
                result = self.answer(entry)
                if result is not None:
                    lines.append(
                        json.dumps(
                            {"custom_id": entry["custom_id"], "result": result},
                            ensure_ascii=False,
                        )
                    )
            if self.reverse_results:
                lines.reverse()  # order must not matter: mapping is by custom_id
            return httpx.Response(200, text="\n".join(lines) + "\n")
        return httpx.Response(404)

    def api(self) -> MessageBatchesAPI:
        return MessageBatchesAPI(
            "test-key", client=httpx.Client(transport=httpx.MockTransport(self.handler))
        )


class FakeTime:
    """Monotonic clock advanced only by ``sleep``."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
