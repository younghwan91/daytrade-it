"""anthropic_client failure paths: malformed model output, retries, HTTP errors, timeouts.

The HTTP layer is an `httpx.MockTransport`; nothing reaches the network.
"""

import json

import httpx
import pytest

from daytrade_it.infrastructure.external.anthropic_client import (
    SIGNAL_THRESHOLD,
    AnthropicClient,
    SchemaError,
    build_prompt,
    parse_features,
)
from daytrade_it.shared.errors.exceptions import ExternalAPIError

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
_VALID_TEXT = json.dumps(_VALID, ensure_ascii=False)


def _text_response(text: str) -> httpx.Response:
    return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})


async def _no_sleep(_seconds: float) -> None:
    return None


async def _client(handler, api_key: str | None = "test-key") -> AnthropicClient:  # noqa: ANN001
    # Transient-error retries (issue #18) wait through `sleep`; skip the real wait.
    client = AnthropicClient(api_key=api_key, sleep=_no_sleep)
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
            body="b",
            category=None,
        )


# --- parse_features: malformed model output ---------------------------------


@pytest.mark.parametrize(
    ("raw", "match"),
    [
        ("", "No JSON object"),
        ("I cannot answer that.", "No JSON object"),
        ('{"subject": "main"', "Unterminated"),
        ("{not json}", "JSON parse failed"),
        ("{}", "Missing field"),
    ],
)
def test_parse_features_malformed_text(raw: str, match: str) -> None:
    with pytest.raises(SchemaError, match=match):
        parse_features(raw)


def test_schema_error_is_a_value_error() -> None:
    assert issubclass(SchemaError, ValueError)


def test_parse_features_takes_the_first_object_and_ignores_extra_keys() -> None:
    raw = "prefix " + json.dumps({**_VALID, "extra": 1}, ensure_ascii=False) + ' {"other": 2}'
    features = parse_features(raw)
    assert features.subject == "main"
    assert not hasattr(features, "extra")


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("specificity", "abc", "not an int"),
        ("specificity", None, "not an int"),
        ("specificity", 2.0, "not an int"),
        ("sentiment_direction", -2, "outside allowed range"),
        ("sentiment_strength", 4, "outside allowed range"),
        ("material_type", "M&A", "outside allowed set"),
        ("reports_price_move", 1, "not a bool"),
    ],
)
def test_parse_features_rejects_wrong_types(field: str, value: object, match: str) -> None:
    with pytest.raises(SchemaError, match=match):
        parse_features({**_VALID, field: value})


def test_parse_features_normalizes_whitespace_and_case_of_bools() -> None:
    features = parse_features(
        {
            **_VALID,
            "subject": " partial ",
            "specificity": " 1 ",
            "reports_price_move": " TRUE ",
            "sentiment_direction": "-1",
        }
    )
    assert features.subject == "partial"
    assert features.specificity == 1
    assert features.reports_price_move is True
    assert features.sentiment_direction == -1


# --- scoring math -----------------------------------------------------------


def test_score_is_sign_symmetric() -> None:
    up = parse_features(_VALID).score()
    down = parse_features({**_VALID, "sentiment_direction": -1}).score()
    assert down == pytest.approx(-up)


def test_score_of_the_reference_payload() -> None:
    """strength 2/3 x (0.5 + 0.5 x magnitude); magnitude = (0.5 + 0.6 + 0.6) / 2.5 = 0.68."""
    features = parse_features(_VALID)
    assert features.magnitude() == pytest.approx(0.68)
    assert features.score() == pytest.approx(2 / 3 * 0.84)


def test_neutral_direction_scores_zero() -> None:
    sentiment = parse_features({**_VALID, "sentiment_direction": 0}).to_sentiment()
    assert sentiment.score == 0.0
    assert sentiment.is_neutral


def test_strongest_material_stays_within_one() -> None:
    features = parse_features(
        {
            **_VALID,
            "persistence": "structural",
            "scale_vs_size": "large",
            "specificity": 3,
            "sentiment_strength": 3,
        }
    )
    assert features.score() == pytest.approx(1.0)
    assert features.score() <= 1.0


@pytest.mark.parametrize(
    ("specificity", "freshness", "expected"),
    [(3, "new", 1.0), (0, "repeat", 0.0), (3, "follow_up", 0.75)],
)
def test_confidence_blends_specificity_and_freshness(
    specificity: int, freshness: str, expected: float
) -> None:
    payload = {**_VALID, "specificity": specificity, "freshness": freshness}
    assert parse_features(payload).to_sentiment().confidence == pytest.approx(expected)


def test_bearish_label_needs_score_below_negative_threshold() -> None:
    sentiment = parse_features({**_VALID, "sentiment_direction": -1}).to_sentiment()
    assert sentiment.score < -SIGNAL_THRESHOLD
    assert sentiment.is_bearish


# --- build_prompt -----------------------------------------------------------


def test_build_prompt_fills_missing_metadata_and_strips_whitespace() -> None:
    _, user = build_prompt(
        code=" 005930 ",
        name=" 삼성전자 ",
        market=None,
        sector=None,
        title=" 제목 ",
        body=" 본문 ",
        category=None,
    )
    assert "삼성전자(005930, -, 업종: -)" in user
    assert "제목: 제목\n" in user
    assert "분류: \n" in user


def test_build_prompt_full_body_variant() -> None:
    kw = {
        "code": "005930",
        "name": "삼성전자",
        "market": "KOSPI",
        "sector": "반도체",
        "title": "t",
        "body": "b",
        "category": "c",
    }
    _, summary = build_prompt(**kw)
    _, full = build_prompt(**kw, full_body=True)
    assert "본문(요약): b" in summary
    assert "본문: b" in full
    assert "본문(요약)" not in full


# --- AnthropicClient: construction ------------------------------------------


def test_missing_api_key_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ExternalAPIError, match="ANTHROPIC_API_KEY not set"):
        AnthropicClient()
    with pytest.raises(ExternalAPIError):
        AnthropicClient(api_key="")


async def test_api_key_falls_back_to_env_and_is_sent_as_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "env-key")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _text_response(_VALID_TEXT)

    features = await _score(await _client(handler, api_key=None))
    assert features.subject == "main"
    [request] = seen
    assert request.headers["x-api-key"] == "env-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert request.method == "POST"
    assert request.url.path == "/v1/messages"


# --- AnthropicClient: retries and failures ----------------------------------


async def test_schema_violation_is_retried_then_succeeds() -> None:
    replies = iter(["not json at all", _VALID_TEXT])
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _text_response(next(replies))

    features = await _score(await _client(handler))
    assert features.subject == "main"
    assert len(calls) == 2


async def test_persistent_schema_violation_raises_after_three_attempts() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return _text_response('{"subject": "headline"}')

    with pytest.raises(ExternalAPIError, match="after 3 attempts"):
        await _score(await _client(handler))
    assert len(calls) == 3


async def test_response_without_text_block_counts_as_schema_violation() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, json={"content": [{"type": "thinking", "thinking": ""}]})

    with pytest.raises(ExternalAPIError, match="No JSON object"):
        await _score(await _client(handler))
    assert len(calls) == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422, 501, 505])
async def test_non_transient_http_error_status_propagates_without_retry(status: int) -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(status, json={"type": "error"})

    with pytest.raises(httpx.HTTPStatusError) as info:
        await _score(await _client(handler))
    assert info.value.response.status_code == status
    assert len(calls) == 1


async def test_timeout_propagates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(httpx.TimeoutException):
        await _score(await _client(handler))


async def test_connection_error_propagates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(httpx.ConnectError):
        await _score(await _client(handler))


async def test_non_json_body_raises_decode_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>gateway</html>")

    with pytest.raises(json.JSONDecodeError):
        await _score(await _client(handler))
