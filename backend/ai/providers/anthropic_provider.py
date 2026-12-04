"""Adaptateur de l'API Claude (README §17.9)."""

import os
import time
from pathlib import Path

import anthropic
from pydantic import ValidationError

from ai.providers.base import (
    LLMError,
    LLMInvalidOutput,
    LLMRefusal,
    LLMRequest,
    LLMResult,
    LLMTimeout,
    LLMTruncated,
    LLMUnavailable,
    LLMUsage,
    strict_schema,
)


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, api_key: str = "", fallbacks: str = "default"):
        self.model = model
        self.fallbacks = fallbacks
        self._api_key = api_key
        self._client = None

    def available(self) -> bool:
        """Des identifiants sont-ils configurés ? (aucun appel réseau)"""
        if self._api_key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            return True
        home = Path.home()
        candidates = [home / ".config" / "anthropic"]
        if os.environ.get("APPDATA"):
            candidates.append(Path(os.environ["APPDATA"]) / "Anthropic")
        if os.environ.get("ANTHROPIC_CONFIG_DIR"):
            candidates.append(Path(os.environ["ANTHROPIC_CONFIG_DIR"]))
        return any(path.is_dir() for path in candidates) or bool(os.environ.get("ANTHROPIC_PROFILE"))

    def _get_client(self):
        if self._client is None:
            # Sans argument : ANTHROPIC_API_KEY ou le profil créé par `ant auth login`.
            self._client = anthropic.Anthropic(api_key=self._api_key) if self._api_key else anthropic.Anthropic()
        return self._client

    def generate_structured(self, req: LLMRequest, output_model):
        params = {
            "model": self.model,
            "max_tokens": req.max_output_tokens,
            "system": req.system,
            "messages": req.messages,
            "output_config": {
                "effort": req.effort,
                "format": {"type": "json_schema", "schema": strict_schema(output_model)},
            },
        }
        started = time.monotonic()
        try:
            client = self._get_client().with_options(timeout=req.timeout_s)
            if self.fallbacks == "default":
                response = client.beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
                )
            else:
                response = client.messages.create(**params)
        except anthropic.APITimeoutError as exc:
            raise LLMTimeout("Délai dépassé") from exc
        except anthropic.RateLimitError as exc:
            raise LLMUnavailable("Limite de débit du fournisseur atteinte") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code in (401, 403) or exc.status_code >= 500:
                raise LLMUnavailable(f"API indisponible ({exc.status_code})") from exc
            raise LLMError(f"Erreur de l'API ({exc.status_code})") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMUnavailable("Connexion au fournisseur impossible") from exc
        except anthropic.AnthropicError as exc:  # identifiants absents, configuration invalide
            raise LLMUnavailable("Fournisseur non configuré") from exc
        except TypeError as exc:  # le SDK signale ainsi l'absence d'identifiants
            if "authentication" in str(exc).lower():
                raise LLMUnavailable("Fournisseur non configuré") from exc
            raise

        usage = LLMUsage(
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_read_input_tokens=response.usage.cache_read_input_tokens or 0,
            latency_ms=round((time.monotonic() - started) * 1000),
        )
        if response.stop_reason == "refusal":
            raise LLMRefusal("Contenu refusé par le modèle")
        if response.stop_reason == "max_tokens":
            raise LLMTruncated("Réponse tronquée")
        # En cas de repli, les blocs précédents appartiennent au modèle qui a refusé : on lit le dernier texte.
        text = next((b.text for b in reversed(response.content) if b.type == "text"), "")
        try:
            parsed = output_model.model_validate_json(text)
        except ValidationError as exc:
            raise LLMInvalidOutput(_errors(exc), text, usage) from exc
        return LLMResult(parsed, text, usage, response.stop_reason, self.name, response.model)


def _errors(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:8])
