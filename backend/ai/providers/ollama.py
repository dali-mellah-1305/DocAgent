"""Adaptateur Ollama (modèle local)."""

import time

import httpx
from pydantic import ValidationError

from ai.providers.base import LLMError, LLMInvalidOutput, LLMRequest, LLMResult, LLMTimeout, LLMUnavailable, LLMUsage


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.model = model

    def available(self) -> bool:
        return bool(self.model)

    def generate_structured(self, req: LLMRequest, output_model):
        started = time.monotonic()
        try:
            r = httpx.post(f"{self.base_url}/api/chat", timeout=req.timeout_s, json={
                "model": self.model,
                "stream": False,
                "format": output_model.model_json_schema(),
                "messages": [{"role": "system", "content": req.system}, *req.messages],
            })
            r.raise_for_status()
            data = r.json()
        except httpx.TimeoutException as exc:
            raise LLMTimeout("Délai dépassé") from exc
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Erreur Ollama ({exc.response.status_code})") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMUnavailable("Ollama injoignable") from exc
        usage = LLMUsage(data.get("prompt_eval_count", 0), data.get("eval_count", 0), 0,
                         round((time.monotonic() - started) * 1000))
        text = data.get("message", {}).get("content", "")
        try:
            parsed = output_model.model_validate_json(text)
        except ValidationError as exc:
            raise LLMInvalidOutput(str(exc)[:800], text, usage) from exc
        return LLMResult(parsed, text, usage, "end_turn", self.name, self.model)
