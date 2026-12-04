"""Gemini Developer API, avec le même contrat structuré que les autres fournisseurs."""

import logging
import time

import httpx
from pydantic import ValidationError

from ai.providers.base import (
    LLMAuthentication,
    LLMError,
    LLMInvalidOutput,
    LLMQuota,
    LLMRefusal,
    LLMRequest,
    LLMResult,
    LLMTimeout,
    LLMUnavailable,
    LLMUsage,
    strict_schema,
)

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
REFUSALS = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION"}
RETRYABLE_STATUS = {408, 500, 502, 503, 504}
RETRYABLE_NETWORK = (httpx.NetworkError, httpx.RemoteProtocolError, httpx.ConnectTimeout, httpx.ReadTimeout)
RETRY_DELAY_S = 0.35
logger = logging.getLogger("docagent.ai")


def _auth_error(response: httpx.Response) -> bool:
    if response.status_code in (401, 403):
        return True
    if response.status_code != 400:
        return False
    try:
        details = response.json()["error"]["details"]
    except (KeyError, TypeError, ValueError):
        return False
    return isinstance(details, list) and any(
        isinstance(item, dict) and item.get("reason") in ("API_KEY_INVALID", "API_KEY_EXPIRED") for item in details
    )


class GeminiProvider:
    name = "gemini"

    def __init__(self, model: str, api_key: str, client: httpx.Client | None = None, *,
                 fallback_keys: tuple[str, ...] = ()):
        self.model = model
        self._keys = tuple(dict.fromkeys(key.strip() for key in (api_key, *fallback_keys) if key.strip()))
        self._client = client if client is not None else httpx.Client(
            limits=httpx.Limits(max_connections=12, max_keepalive_connections=6, keepalive_expiry=30),
        )

    def available(self) -> bool:
        return bool(self._keys)

    def _post(self, payload: dict, timeout_s: float) -> tuple[httpx.Response, LLMUsage]:
        if not self.available():
            raise LLMAuthentication("Aucune clé Gemini n’est configurée.")
        started = time.monotonic()
        deadline = started + timeout_s
        usage = LLMUsage()
        key_index = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LLMTimeout("Délai Gemini dépassé.", usage=usage)
            keys_left = len(self._keys) - key_index
            switch = keys_left > 1
            # Un refus propre à une clé (429, clé invalide) arrive en quelques millisecondes : seule une réponse
            # lente consomme le délai. La première tentative en garde donc la moitié, pas 1/n, pour ne pas
            # abandonner une génération presque terminée (chaque requête abandonnée compte dans le quota).
            attempt_timeout = remaining / 2 if switch else remaining
            try:
                response = self._client.post(
                    f"{BASE_URL}/models/{self.model}:generateContent",
                    headers={"x-goog-api-key": self._keys[key_index]}, timeout=attempt_timeout, json=payload,
                )
            except httpx.HTTPError as exc:
                error_type = LLMTimeout if isinstance(exc, httpx.TimeoutException) else LLMUnavailable
                retryable = isinstance(exc, RETRYABLE_NETWORK)
                reason = type(exc).__name__
                response = None
            else:
                retryable = response.status_code in RETRYABLE_STATUS
                retryable = retryable or (switch and (response.status_code == 429 or _auth_error(response)))
                reason = f"HTTP_{response.status_code}"
                if not retryable:
                    usage.latency_ms = round((time.monotonic() - started) * 1000)
                    return response, usage

            usage.latency_ms = round((time.monotonic() - started) * 1000)
            retry_same_key = len(self._keys) == 1 and usage.transport_retries == 0
            delay = RETRY_DELAY_S if retry_same_key else 0
            if retry_same_key and response is not None and (after := response.headers.get("Retry-After", "")).isascii() and after.isdecimal():
                delay = max(delay, float(after))
            retry = retryable and (switch or retry_same_key) and deadline - time.monotonic() > delay
            event = ("gemini key failover" if switch else "gemini retry") if retry else "gemini request failed"
            logger.warning(event, extra={
                "provider": self.name, "model": self.model, "outcome": reason, "latency_ms": usage.latency_ms,
            })
            if not retry:
                if response is not None:
                    return response, usage
                message = "Délai Gemini dépassé." if error_type is LLMTimeout else "Gemini est temporairement indisponible."
                raise error_type(message, usage=usage) from None
            if switch:
                key_index += 1
            elif delay:
                time.sleep(delay)
            usage.transport_retries += 1

    def generate_structured(self, req: LLMRequest, output_model):
        contents = [{"role": "model" if item["role"] == "assistant" else "user",
                     "parts": [{"text": item["content"]}]} for item in req.messages]
        response, usage = self._post({
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": contents,
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": strict_schema(output_model),
                "maxOutputTokens": req.max_output_tokens,
            },
        }, req.timeout_s)

        if _auth_error(response):
            raise LLMAuthentication("Gemini a refusé l’authentification ou l’accès au modèle.", usage=usage)
        if response.status_code == 429:
            raise LLMQuota("Quota Gemini atteint.", usage=usage)
        if response.status_code in (408, 504):
            raise LLMTimeout("Délai Gemini dépassé.", usage=usage)
        if response.status_code >= 500:
            raise LLMUnavailable("Gemini est temporairement indisponible.", usage=usage)
        if not response.is_success:
            raise LLMError(f"Requête Gemini refusée ({response.status_code}).", usage=usage)

        try:
            data = response.json()
        except ValueError:
            raise LLMInvalidOutput("Réponse Gemini non JSON.", usage=usage) from None
        if not isinstance(data, dict):
            raise LLMInvalidOutput("Réponse Gemini invalide.", usage=usage)
        usage_data = data.get("usageMetadata") or {}
        usage.input_tokens = usage_data.get("promptTokenCount", 0)
        usage.output_tokens = usage_data.get("candidatesTokenCount", 0) + usage_data.get("thoughtsTokenCount", 0)
        usage.cache_read_input_tokens = usage_data.get("cachedContentTokenCount", 0)
        candidate = next(iter(data.get("candidates") or []), {})
        stop = candidate.get("finishReason", "STOP")
        feedback = data.get("promptFeedback") or {}
        if feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED") or stop in REFUSALS:
            raise LLMRefusal("Gemini a refusé de traiter ce contenu.", usage=usage)
        parts = (candidate.get("content") or {}).get("parts") or []
        raw = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        if stop == "MAX_TOKENS":
            raise LLMInvalidOutput("La sortie Gemini a été tronquée.", raw, usage)
        try:
            parsed = output_model.model_validate_json(raw)
        except ValidationError as exc:
            raise LLMInvalidOutput(exc.json(include_input=False, include_url=False)[:800], raw, usage) from None
        return LLMResult(parsed, raw, usage, stop, self.name, data.get("modelVersion") or self.model)
