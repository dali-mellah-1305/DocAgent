import httpx
import pytest
from pydantic import BaseModel

from ai.providers.base import LLMAuthentication, LLMError, LLMQuota, LLMRequest, LLMUnavailable
from ai.providers.gemini import GeminiProvider


class Answer(BaseModel):
    message: str


@pytest.fixture
def send(monkeypatch):
    monkeypatch.setattr("ai.providers.gemini.RETRY_DELAY_S", 0)

    def generate(outcomes, fallback_keys=(), requests=None):
        responses = iter(outcomes)

        def handler(request):
            if requests is not None:
                requests.append(request)
            outcome = next(responses)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            provider = GeminiProvider("test-model", "test-key", client=client, fallback_keys=fallback_keys)
            return provider.generate_structured(LLMRequest("test", [], timeout_s=1), Answer)

    return generate


def success_response():
    return httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": '{"message":"Bonjour"}'}]}}],
        "usageMetadata": {"promptTokenCount": 10},
    })


@pytest.mark.parametrize("failure", [httpx.Response(503), httpx.RemoteProtocolError("connection closed")])
def test_gemini_recovers_from_one_transient_failure(send, failure):
    result = send([failure, success_response()])
    assert result.parsed.message == "Bonjour"
    assert result.usage.input_tokens == 10
    assert result.usage.transport_retries == 1


def test_gemini_limits_retry_to_the_remaining_time_and_one_attempt(send):
    with pytest.raises(LLMUnavailable) as unavailable:
        send([httpx.Response(503), httpx.Response(503)])
    assert unavailable.value.usage.transport_retries == 1
    with pytest.raises(LLMUnavailable) as unavailable:
        send([httpx.Response(503, headers={"Retry-After": "60"})])
    assert unavailable.value.usage.transport_retries == 0


@pytest.mark.parametrize(("status", "error"), [(403, LLMAuthentication), (429, LLMQuota)])
def test_gemini_keeps_authentication_and_quota_errors(send, status, error):
    with pytest.raises(error) as rejected:
        send([httpx.Response(status)])
    assert rejected.value.usage.transport_retries == 0


@pytest.mark.parametrize("first", [httpx.Response(503), httpx.ReadTimeout("no response"), httpx.Response(403)])
def test_gemini_tries_distinct_keys_in_order(send, first):
    requests = []
    result = send([first, httpx.Response(429), success_response()], ("key-2", "key-3"), requests)
    assert result.parsed.message == "Bonjour"
    assert result.usage.transport_retries == 2
    assert [request.headers["x-goog-api-key"] for request in requests] == ["test-key", "key-2", "key-3"]
    # La première clé garde la moitié du délai, la dernière tout le temps restant.
    assert 0.4 <= requests[0].extensions["timeout"]["read"] <= 1 / 2


def test_gemini_recovers_from_an_invalid_key_response_and_skips_duplicates(send):
    invalid = httpx.Response(400, json={"error": {"details": [{"reason": "API_KEY_INVALID"}]}})
    requests = []
    result = send([invalid, success_response()], ("test-key", "key-2"), requests)
    assert result.usage.transport_retries == 1
    assert [request.headers["x-goog-api-key"] for request in requests] == ["test-key", "key-2"]


def test_gemini_reaches_the_fifth_key(send):
    requests = []
    fallback_keys = ("key-2", "key-3", "key-4", "key-5")
    result = send([
        httpx.Response(503), httpx.ReadTimeout("no response"), httpx.Response(403),
        httpx.Response(429), success_response(),
    ], fallback_keys, requests)
    assert result.parsed.message == "Bonjour"
    assert result.usage.transport_retries == 4
    assert [request.headers["x-goog-api-key"] for request in requests] == ["test-key", *fallback_keys]


def test_gemini_keeps_terminal_errors_and_does_not_rotate_for_an_invalid_payload(send):
    with pytest.raises(LLMQuota) as capped:
        send([httpx.Response(503), httpx.Response(429), httpx.Response(429)], ("key-2", "key-3"))
    assert capped.value.usage.transport_retries == 2
    with pytest.raises(LLMError) as invalid:
        send([httpx.Response(400)], ("key-2", "key-3"))
    assert invalid.value.usage.transport_retries == 0
