"""Fournisseur principal, secours et disjoncteur (README §17.9)."""

import threading
import time
from dataclasses import replace

from ai.providers.base import LLMRequest, LLMResult, LLMUnavailable
from config.env import get_env

FAILURES_TO_OPEN = 3
OPEN_SECONDS = 60


class Router:
    def __init__(self, primary, fallback=None):
        self.primary = primary
        self.fallback = fallback
        self._failures = 0
        self._open_until = 0.0
        self._lock = threading.Lock()

    @property
    def name(self):
        return self.primary.name

    @property
    def model(self):
        return self.primary.model

    def circuit_open(self) -> bool:
        return time.monotonic() < self._open_until

    def available(self) -> bool:
        if self.primary.available() and not self.circuit_open():
            return True
        return bool(self.fallback and self.fallback.available())

    def status(self) -> dict:
        primary = "unconfigured" if not self.primary.available() else "circuit_open" if self.circuit_open() else "ok"
        fallback = "disabled" if not self.fallback else "ok" if self.fallback.available() else "unconfigured"
        return {"llm_primary": primary, "llm_fallback": fallback, "provider": self.primary.name, "model": self.primary.model}

    def _record(self, ok: bool):
        with self._lock:
            if ok:
                self._failures = 0
                return
            self._failures += 1
            if self._failures >= FAILURES_TO_OPEN:
                self._open_until = time.monotonic() + OPEN_SECONDS
                self._failures = 0

    def generate_structured(self, req: LLMRequest, output_model) -> LLMResult:
        started = time.monotonic()
        error = LLMUnavailable("Aucun fournisseur IA disponible")
        if self.primary.available() and not self.circuit_open():
            try:
                result = self.primary.generate_structured(req, output_model)
                self._record(True)
                return result
            except Exception as exc:
                if not getattr(exc, "transient", False):
                    raise
                self._record(False)
                error = exc
        if self.fallback and self.fallback.available():
            remaining = req.timeout_s - (time.monotonic() - started)
            if remaining > 0:
                return self.fallback.generate_structured(replace(req, timeout_s=remaining), output_model)
        raise error


_router: Router | None = None


def build_provider(name: str):
    env = get_env()
    if name == "anthropic":
        from ai.providers.anthropic_provider import AnthropicProvider

        return AnthropicProvider(env.anthropic_model, env.anthropic_api_key, env.anthropic_fallbacks)
    if name == "ollama":
        from ai.providers.ollama import OllamaProvider

        return OllamaProvider(env.ollama_base_url, env.ollama_model)
    if name == "gemini":
        from ai.providers.gemini import GeminiProvider

        return GeminiProvider(env.gemini_model, env.gemini_api_key.get_secret_value(), fallback_keys=(
            env.gemini_api_key_2.get_secret_value(), env.gemini_api_key_3.get_secret_value(),
            env.gemini_api_key_4.get_secret_value(), env.gemini_api_key_5.get_secret_value(),
        ))
    if name == "mock":
        from ai.providers.mock import MockProvider

        return MockProvider()
    return None


def get_router() -> Router:
    global _router
    if _router is None:
        env = get_env()
        _router = Router(build_provider(env.llm_provider), build_provider(env.llm_fallback_provider))
    return _router


def set_router(router: Router | None):
    """Pour les tests."""
    global _router
    _router = router
