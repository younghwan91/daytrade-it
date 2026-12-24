"""Message Batches helper for offline LLM judging (re-judging, prompt evaluation).

AGENTS.md requires re-judging and prompt evaluation to use the Batch API instead of a
synchronous ``/v1/messages`` loop (half price, no rate-limit storms). The live daemon
keeps the synchronous ``AnthropicClient`` path -- it needs an answer within one poll
interval.

Each request body is ``anthropic_client.request_payload`` unchanged (model
``claude-haiku-5-5``, ``thinking`` disabled, no ``temperature``, ``cache_control`` system
block), and each answer is read with the same ``anthropic_client.response_text``, so
callers parse it with the parser their synchronous path used and the judgment format is
identical.

Flow of :func:`run_message_batch` (reference: quant-airflow ``collectors/news_judge.py``):

1. Batches the ledger lists as created but not collected are polled and collected first --
   a rerun resumes them instead of paying for the same items again.
2. Requests whose key is not in any open batch go out in ONE new batch. The batch id and
   the ``custom_id -> key`` map are appended to the ledger right after ``create`` returns.
   ``create`` is never retried: after a 5xx or a dropped connection the batch may exist,
   and a retry would bill every item twice.
3. Every batch is polled until ``processing_status == "ended"`` (or the poll timeout),
   its ``results_url`` JSONL is read and mapped back to keys, the caller's ``on_results``
   stores them, and only then a ``collected`` row (with every errored / expired /
   canceled / missing item) closes the batch in the ledger. A crash in between makes
   the next run collect the same batch again, which callers skip by key.

Item failures never raise; they come back with ``text=None`` and are recorded. A succeeded
item also carries the answer's ``usage`` token counts (cache writes/reads included), so a
prompt evaluation can check that its system prefix is actually cached (issue #24). A batch
still running at the timeout stays open and is counted in ``in_flight``.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from daytrade_it.infrastructure.external.anthropic_client import (
    DEFAULT_MODEL,
    is_retryable_status,
    request_payload,
    response_text,
)
from daytrade_it.shared.config.runtime_env import AnthropicEnv, secret_value
from daytrade_it.shared.errors.exceptions import ExternalAPIError
from daytrade_it.shared.jsonl import append_jsonl_line, read_jsonl
from daytrade_it.shared.logging import get_logger

__all__ = [
    "BATCHES_URL",
    "BATCH_HTTP_TIMEOUT_S",
    "BATCH_POLL_INTERVAL_S",
    "BATCH_POLL_TIMEOUT_S",
    "MAX_BATCH_REQUESTS",
    "BatchItemResult",
    "BatchRequest",
    "BatchRunSummary",
    "BatchSubmitError",
    "MessageBatchesAPI",
    "batch_request_body",
    "ledger_attempts",
    "run_message_batch",
]

logger = get_logger(__name__)

#: Message Batches endpoint and the ``anthropic-version`` it is called with.
BATCHES_URL = "https://api.anthropic.com/v1/messages/batches"
_ANTHROPIC_VERSION = "2023-06-01"
#: Per-request timeout of the batch HTTP client, seconds (results files can be large).
BATCH_HTTP_TIMEOUT_S = 60.0
#: Wait between status polls, seconds. Most batches end within an hour.
BATCH_POLL_INTERVAL_S = 60.0
#: Longest wait for open batches, seconds. The API ends (expires) a batch after 24 h, so
#: a batch still open past this is left in the ledger for the next run.
BATCH_POLL_TIMEOUT_S = 24 * 3600.0
#: Request-count limit of one Message Batch.
MAX_BATCH_REQUESTS = 100_000

#: ``processing_status`` of a batch whose results are ready.
_STATUS_ENDED = "ended"
#: Result types of one item; anything but ``succeeded`` carries no message.
_RESULT_SUCCEEDED = "succeeded"
#: Item status for a custom_id the results file did not mention.
_RESULT_MISSING = "missing"
#: Ledger row kinds.
_EVENT_CREATED = "created"
_EVENT_COLLECTED = "collected"


class BatchSubmitError(ExternalAPIError):
    """``create`` failed; the batch may or may not exist. Never retried automatically."""


@dataclass(frozen=True)
class BatchRequest:
    """One item to judge.

    Attributes:
        key: The caller's cache key (any string; it is not sent to the API).
        system: System prompt text.
        user: User prompt text.
    """

    key: str
    system: str
    user: str


@dataclass(frozen=True)
class BatchItemResult:
    """The outcome of one batch item.

    Attributes:
        key: The caller's cache key.
        custom_id: The id the item carried inside its batch.
        batch_id: The batch it belonged to.
        status: ``succeeded``, ``errored``, ``expired``, ``canceled`` or ``missing``.
        text: First text block of the answer (as the sync path reads it); None unless
            ``status`` is ``succeeded``.
        error: Short error description for a failed item, else None.
        usage: Integer fields of the answer's ``usage`` (``input_tokens``,
            ``output_tokens``, ``cache_creation_input_tokens``,
            ``cache_read_input_tokens``, ...), so callers can check prompt caching;
            None when the item failed or the answer carried no ``usage``.
    """

    key: str
    custom_id: str
    batch_id: str
    status: str
    text: str | None
    error: str | None = None
    usage: dict[str, int] | None = None


@dataclass
class BatchRunSummary:
    """What one :func:`run_message_batch` call did.

    Attributes:
        resumed_batches: Open ledger batches picked up from an earlier run.
        new_batch_id: Id of the batch created by this call, or None.
        submitted: Items sent in that new batch.
        succeeded: Items collected with an answer.
        failed: Items collected without one (errored / expired / canceled / missing).
        in_flight: Items in batches still open when polling stopped (next run collects).
    """

    resumed_batches: int = 0
    new_batch_id: str | None = None
    submitted: int = 0
    succeeded: int = 0
    failed: list[BatchItemResult] = field(default_factory=list)
    in_flight: int = 0


def batch_request_body(custom_id: str, model: str, request: BatchRequest) -> dict[str, Any]:
    """One entry of the ``requests`` array: the sync request body under ``params``.

    Args:
        custom_id: Id unique within the batch (``^[a-zA-Z0-9_-]{1,64}$``).
        model: Model id.
        request: The item.

    Returns:
        ``{"custom_id": ..., "params": request_payload(model, system, user)}``.
    """
    return {
        "custom_id": custom_id,
        "params": request_payload(model, request.system, request.user),
    }


class MessageBatchesAPI:
    """Thin raw-httpx client for ``/v1/messages/batches`` (no SDK, as the sync client).

    Tests inject an ``httpx.Client`` built on ``httpx.MockTransport``.
    """

    def __init__(self, api_key: str | None = None, *, client: httpx.Client | None = None) -> None:
        """Resolve the API key and the HTTP client.

        Args:
            api_key: Anthropic API key; falls back to ``ANTHROPIC_API_KEY``
                (``AnthropicEnv``).
            client: HTTP client to use; a new one with ``BATCH_HTTP_TIMEOUT_S`` if None.

        Raises:
            ExternalAPIError: If no API key is passed or set in the environment.
        """
        key = api_key or secret_value(AnthropicEnv().api_key)
        if not key:
            raise ExternalAPIError("ANTHROPIC_API_KEY not set")
        self._headers = {
            "x-api-key": key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        self._client = client or httpx.Client(timeout=BATCH_HTTP_TIMEOUT_S)

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def create(self, requests: list[dict[str, Any]]) -> str:
        """Create a batch, exactly once.

        Args:
            requests: Entries built by :func:`batch_request_body`.

        Returns:
            The batch id.

        Raises:
            BatchSubmitError: On any HTTP or transport error, or a response without an
                id. Not retried: the batch may exist even after an error.
        """
        try:
            response = self._client.post(
                BATCHES_URL, headers=self._headers, json={"requests": requests}
            )
            response.raise_for_status()
            batch_id = response.json().get("id")
        except (httpx.HTTPError, ValueError) as exc:
            raise BatchSubmitError(
                f"batch create failed ({type(exc).__name__}); the batch may still exist -- "
                "check the Anthropic console before rerunning (create is never retried)"
            ) from exc
        if not isinstance(batch_id, str) or not batch_id:
            raise BatchSubmitError("batch create returned no id; check the Anthropic console")
        return batch_id

    def retrieve(self, batch_id: str) -> dict[str, Any]:
        """Read a batch's status.

        Args:
            batch_id: The batch id.

        Returns:
            The batch object (``processing_status``, ``results_url``, ...).

        Raises:
            httpx.HTTPStatusError: On a non-2xx answer.
            httpx.TransportError: On a timeout or network error.
        """
        response = self._client.get(f"{BATCHES_URL}/{batch_id}", headers=self._headers)
        response.raise_for_status()
        body: dict[str, Any] = response.json()
        return body

    def results(self, results_url: str) -> list[dict[str, Any]]:
        """Read an ended batch's results file (JSONL, one object per item).

        Lines that are blank or not a JSON object are skipped (the item then counts as
        ``missing``).

        Args:
            results_url: ``results_url`` of the ended batch.

        Returns:
            The decoded result objects.

        Raises:
            httpx.HTTPStatusError: On a non-2xx answer.
            httpx.TransportError: On a timeout or network error.
        """
        response = self._client.get(results_url, headers=self._headers)
        response.raise_for_status()
        rows: list[dict[str, Any]] = []
        # Not splitlines(): it also breaks at U+2028/U+2029/U+0085, which are legal unescaped
        # inside a JSON string, and a cut answer would count as missing and be paid for again.
        for line in response.text.split("\n"):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except ValueError:
                logger.warning("anthropic_batch: unreadable result line skipped")
                continue
            if isinstance(value, dict):
                rows.append(value)
        return rows


@dataclass
class _OpenBatch:
    """A ledger batch that has not been collected yet."""

    batch_id: str
    items: dict[str, str]


def _utc_now() -> str:
    """Current UTC time as ISO 8601 text, for ledger rows.

    Returns:
        ``datetime.now(UTC).isoformat()``.
    """
    return dt.datetime.now(dt.UTC).isoformat()


def _open_batches(ledger_path: Path) -> list[_OpenBatch]:
    """Batches created in the ledger without a ``collected`` row, in creation order.

    Args:
        ledger_path: The batch ledger (JSONL); a missing file means no batches.

    Returns:
        The open batches.
    """
    if not ledger_path.exists():
        return []
    created: dict[str, _OpenBatch] = {}
    collected: set[str] = set()
    for row in read_jsonl(ledger_path, required_keys=("event", "batch_id")).rows:
        batch_id = str(row["batch_id"])
        if row["event"] == _EVENT_CREATED and isinstance(row.get("items"), dict):
            created[batch_id] = _OpenBatch(
                batch_id, {str(k): str(v) for k, v in row["items"].items()}
            )
        elif row["event"] == _EVENT_COLLECTED:
            collected.add(batch_id)
    return [b for batch_id, b in created.items() if batch_id not in collected]


def ledger_attempts(ledger_path: Path) -> dict[str, list[str]]:
    """Every batch each key was sent in, from the ledger's ``created`` rows.

    A caller that caps resends counts attempts here: the ledger is written right after
    each ``create``, so it survives crashes and reruns.

    Args:
        ledger_path: The batch ledger (JSONL); a missing file means no attempts.

    Returns:
        ``{key: [batch_id, ...]}`` in ledger (creation) order; ``len`` is the attempt
        count and the first id is the key's first batch.
    """
    attempts: dict[str, list[str]] = {}
    if not ledger_path.exists():
        return attempts
    for row in read_jsonl(ledger_path, required_keys=("event", "batch_id")).rows:
        if row["event"] != _EVENT_CREATED or not isinstance(row.get("items"), dict):
            continue
        batch_id = str(row["batch_id"])
        for key in row["items"].values():
            attempts.setdefault(str(key), []).append(batch_id)
    return attempts


def _error_text(result: dict[str, Any]) -> str | None:
    """Short description of a failed item's error (type and message, no prompt text).

    Args:
        result: The item's ``result`` object.

    Returns:
        ``"<type>: <message>"`` for ``errored``; None when there is no error object.
    """
    error = result.get("error")
    if not isinstance(error, dict):
        return None
    inner = error.get("error") if isinstance(error.get("error"), dict) else error
    return f"{inner.get('type', 'error')}: {inner.get('message', '')}".strip()


def _usage_counts(message: dict[str, Any]) -> dict[str, int] | None:
    """The integer token counts of a succeeded item's ``usage`` object.

    Nested objects (e.g. ``cache_creation`` per TTL) and non-integer values
    (``service_tier``) are dropped; the top-level counts are what callers need.

    Args:
        message: The item's ``result.message`` object.

    Returns:
        ``{field: count}`` for every integer field of ``usage``; None when the
        message has no ``usage`` object.
    """
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return None
    return {str(k): v for k, v in usage.items() if isinstance(v, int) and not isinstance(v, bool)}


def _map_results(batch: _OpenBatch, rows: Iterable[dict[str, Any]]) -> list[BatchItemResult]:
    """Map results-file rows back to keys; every ledger item yields exactly one result.

    Args:
        batch: The ledger batch (``custom_id -> key``).
        rows: Decoded results-file rows.

    Returns:
        One result per ledger item, in ledger order. A custom_id the file does not
        mention is ``missing``; one the ledger does not know is ignored.
    """
    by_id: dict[str, BatchItemResult] = {}
    for row in rows:
        custom_id = str(row.get("custom_id", ""))
        if custom_id not in batch.items:
            logger.warning("anthropic_batch: unknown custom_id in results", batch=batch.batch_id)
            continue
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        status = str(result.get("type", _RESULT_MISSING))
        key = batch.items[custom_id]
        if status == _RESULT_SUCCEEDED and isinstance(result.get("message"), dict):
            message = result["message"]
            by_id[custom_id] = BatchItemResult(
                key,
                custom_id,
                batch.batch_id,
                status,
                response_text(message),
                usage=_usage_counts(message),
            )
        else:
            by_id[custom_id] = BatchItemResult(
                key, custom_id, batch.batch_id, status, None, _error_text(result)
            )
    mapped: list[BatchItemResult] = []
    for cid, key in batch.items.items():
        item = by_id.get(cid)
        if item is None:
            item = BatchItemResult(
                key, cid, batch.batch_id, _RESULT_MISSING, None, "no result line"
            )
        mapped.append(item)
    return mapped


def _try_collect(api: MessageBatchesAPI, batch: _OpenBatch) -> list[BatchItemResult] | None:
    """Collect one batch if it has ended.

    A transient read error (429/529/5xx, timeout, network) counts as "not yet" -- reads
    cost nothing and the next poll tries again.

    Args:
        api: Batches client.
        batch: The open batch.

    Returns:
        The mapped results once ended (every item ``missing`` if the server has archived
        them); None while it is still processing.

    Raises:
        httpx.HTTPStatusError: On a non-retryable status (e.g. 404 unknown batch).
    """
    try:
        info = api.retrieve(batch.batch_id)
        if info.get("processing_status") != _STATUS_ENDED:
            return None
        if info.get("archived_at"):
            # The results are gone for good (kept 29 days). Close the batch with every item
            # missing; left open it would be polled forever and its keys never sent again.
            logger.error("anthropic_batch: results archived, items lost", batch=batch.batch_id)
            return _map_results(batch, [])
        results_url = info.get("results_url")
        if not isinstance(results_url, str) or not results_url:
            return None
        rows = api.results(results_url)
    except httpx.HTTPStatusError as exc:
        if not is_retryable_status(exc.response.status_code):
            raise
        logger.warning(
            "anthropic_batch: transient read error, polling again",
            batch=batch.batch_id,
            status=exc.response.status_code,
        )
        return None
    except httpx.TransportError as exc:
        logger.warning(
            "anthropic_batch: transient read error, polling again",
            batch=batch.batch_id,
            error=type(exc).__name__,
        )
        return None
    return _map_results(batch, rows)


def _dedupe(requests: Iterable[BatchRequest]) -> list[BatchRequest]:
    """Drop repeated keys, keeping the first request of each.

    Args:
        requests: Requests in caller order.

    Returns:
        Requests with unique keys.
    """
    seen: set[str] = set()
    unique: list[BatchRequest] = []
    for request in requests:
        if request.key not in seen:
            seen.add(request.key)
            unique.append(request)
    return unique


def run_message_batch(
    requests: Iterable[BatchRequest],
    *,
    ledger_path: Path,
    on_results: Callable[[list[BatchItemResult]], None],
    model: str = DEFAULT_MODEL,
    api: MessageBatchesAPI | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    poll_interval_s: float = BATCH_POLL_INTERVAL_S,
    poll_timeout_s: float = BATCH_POLL_TIMEOUT_S,
) -> BatchRunSummary:
    """Resume open batches, submit the rest in one new batch, wait, and hand back results.

    Pass only items the caller has not cached. Items already inside an open ledger batch
    are not sent again, whatever that batch's outcome; a failed item is sent again only
    by a later run (once the caller still finds it uncached).

    Args:
        requests: Items to judge; repeated keys are sent once.
        ledger_path: Batch ledger (JSONL), one per cache file. Created if missing.
        on_results: Called once per collected batch with every item's result, before the
            batch is marked collected. Results of a resumed batch may include keys the
            caller did not ask for this time.
        model: Model id for every request.
        api: Batches client; built from ``ANTHROPIC_API_KEY`` only when there is work.
        sleep: Blocking sleep between polls.
        clock: Monotonic clock (seconds) for the poll timeout.
        poll_interval_s: Wait between polls, seconds.
        poll_timeout_s: Longest total wait, seconds; open batches stay in the ledger.

    Returns:
        Counts of this call (see :class:`BatchRunSummary`).

    Raises:
        BatchSubmitError: If ``create`` fails (not retried; already collected batches
            were delivered and closed first).
        ValueError: If more than ``MAX_BATCH_REQUESTS`` items would go in one batch.
        ExternalAPIError: If there is work and no API key.
        httpx.HTTPStatusError: On a non-retryable status while polling.
    """
    summary = BatchRunSummary()
    open_batches = _open_batches(ledger_path)
    summary.resumed_batches = len(open_batches)
    in_open = {key for batch in open_batches for key in batch.items.values()}
    pending = [r for r in _dedupe(requests) if r.key not in in_open]
    if len(pending) > MAX_BATCH_REQUESTS:
        raise ValueError(f"{len(pending)} requests exceed one batch ({MAX_BATCH_REQUESTS})")
    if not open_batches and not pending:
        return summary

    batches_api = api or MessageBatchesAPI()

    def collect_ended() -> None:
        """Collect every open batch that has ended, closing each in the ledger."""
        for batch in list(open_batches):
            results = _try_collect(batches_api, batch)
            if results is None:
                continue
            on_results(results)
            failed = [r for r in results if r.text is None]
            summary.succeeded += len(results) - len(failed)
            summary.failed.extend(failed)
            row = {
                "event": _EVENT_COLLECTED,
                "batch_id": batch.batch_id,
                "collected_at": _utc_now(),
                "succeeded": len(results) - len(failed),
                "failed": [
                    {"custom_id": r.custom_id, "key": r.key, "status": r.status, "error": r.error}
                    for r in failed
                ],
            }
            append_jsonl_line(ledger_path, json.dumps(row, ensure_ascii=False))
            open_batches.remove(batch)

    try:
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        # Earlier runs' batches first: if create fails below, their results are already stored.
        collect_ended()

        if pending:
            items = {f"r{i}": request.key for i, request in enumerate(pending)}
            bodies = [
                batch_request_body(cid, model, request)
                for cid, request in zip(items, pending, strict=True)
            ]
            batch_id = batches_api.create(bodies)
            # Before the ledger write: if that fails, this line is the only record of a paid batch.
            logger.info("anthropic_batch: batch created", batch=batch_id, items=len(items))
            row = {
                "event": _EVENT_CREATED,
                "batch_id": batch_id,
                "model": model,
                "created_at": _utc_now(),
                "items": items,
            }
            append_jsonl_line(ledger_path, json.dumps(row, ensure_ascii=False))
            open_batches.append(_OpenBatch(batch_id, items))
            summary.new_batch_id = batch_id
            summary.submitted = len(items)

        deadline = clock() + poll_timeout_s
        while True:
            collect_ended()
            if not open_batches or clock() >= deadline:
                break
            sleep(poll_interval_s)
        summary.in_flight = sum(len(batch.items) for batch in open_batches)
        return summary
    finally:
        if api is None:
            batches_api.close()
