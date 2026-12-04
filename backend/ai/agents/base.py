"""Contrat commun d'un agent (README §17.2) : sortie structurée, une réparation, canari."""

import logging
import secrets
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from ai import config
from ai.providers.base import LLMInvalidOutput, LLMRequest, LLMUsage
from config.env import get_env

logger = logging.getLogger("docagent.ai")
CANARY = f"cnr-{secrets.token_hex(8)}"
PROMPTS = Path(__file__).resolve().parent.parent / "prompts"


@lru_cache
def load_prompt(name: str) -> str:
    return (PROMPTS / f"{name}.v1.md").read_text(encoding="utf-8").strip()


def fill(text: str, values: dict) -> str:
    # Remplacement explicite : les prompts contiennent des accolades littérales.
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


@dataclass
class AgentResult:
    agent: str
    status: str  # completed | failed
    output: object = None
    usage: LLMUsage = field(default_factory=LLMUsage)
    attempts: int = 1
    error_code: str | None = None
    provider: str = ""
    model: str = ""
    effort: str = "medium"
    warnings: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "completed"


def run_agent(router, agent: str, agent_name: str, role_prompts: list[str], user_content: str, output_model,
              *, doc_language: str = "fr", values: dict | None = None, timeout_s: float | None = None,
              history: list[dict] | None = None) -> AgentResult:
    env = get_env()
    effort = config.EFFORT[agent]
    system = fill(load_prompt("common"), {"agent_name": agent_name, "ui_language": "français",
                                          "doc_language": doc_language, "canary": CANARY})
    for name in role_prompts:
        system += "\n\n" + fill(load_prompt(name), values or {})
    messages = [*(history or []), {"role": "user", "content": user_content}]
    request = LLMRequest(system=system, messages=messages, effort=effort, agent=agent,
                         max_output_tokens=env.llm_max_output_tokens,
                         timeout_s=timeout_s or env.llm_timeout_seconds)
    deadline = time.monotonic() + request.timeout_s
    usage = LLMUsage()
    result = AgentResult(agent, "failed", effort=effort, usage=usage, provider=router.name, model=router.model)

    def add(extra: LLMUsage):
        usage.input_tokens += extra.input_tokens
        usage.output_tokens += extra.output_tokens
        usage.cache_read_input_tokens += extra.cache_read_input_tokens
        usage.latency_ms += extra.latency_ms
        usage.transport_retries += extra.transport_retries

    for attempt in (1, 2):
        request.timeout_s = deadline - time.monotonic()
        if request.timeout_s <= 0:
            result.error_code = "LLM_TIMEOUT"
            break
        result.attempts = attempt
        try:
            response = router.generate_structured(request, output_model)
        except LLMInvalidOutput as exc:
            add(exc.usage)
            if CANARY in exc.raw_text:
                result.error_code = "PROMPT_INJECTION_SUSPECTED"
                result.warnings.append({"code": result.error_code, "message": "Sortie écartée.", "block_id": None})
                break
            result.error_code = exc.code
            if attempt == 1:  # une seule réparation, avec les erreurs renvoyées au modèle
                request.messages = [
                    *messages,
                    {"role": "assistant", "content": exc.raw_text[:3000] or "{}"},
                    {"role": "user",
                     "content": f"Ta réponse n'est pas conforme au schéma : {exc}. Renvoie l'objet JSON corrigé."},
                ]
                continue
            break
        except Exception as exc:  # aucune exception d'agent ne remonte à l'utilisateur
            if (attempt_usage := getattr(exc, "usage", None)) is not None:
                add(attempt_usage)
            result.error_code = getattr(exc, "code", "INTERNAL_ERROR")
            if result.error_code == "INTERNAL_ERROR":
                logger.exception("agent failure", extra={"agent": agent})
            break
        add(response.usage)
        result.provider, result.model = response.provider, response.model
        if CANARY in response.raw_text:
            result.error_code = "PROMPT_INJECTION_SUSPECTED"
            result.warnings.append({"code": "PROMPT_INJECTION_SUSPECTED", "message": "Sortie écartée.", "block_id": None})
            break
        result.status, result.output, result.error_code = "completed", response.parsed, None
        result.warnings = [w.model_dump() for w in getattr(response.parsed, "warnings", [])]
        break

    logger.info("agent", extra={"agent": agent, "provider": result.provider, "model": result.model,
                                "tokens_in": usage.input_tokens, "tokens_out": usage.output_tokens,
                                "latency_ms": usage.latency_ms, "outcome": result.error_code or "ok"})
    return result


def trace(result: AgentResult, items: int = 0, drop_reasons: dict | None = None) -> dict:
    env = get_env()
    cost = 0.0
    if result.provider == "anthropic":
        cost = (result.usage.input_tokens * env.llm_price_input_per_mtok
                + result.usage.output_tokens * env.llm_price_output_per_mtok) / 1_000_000
    drop_reasons = drop_reasons or {}
    return {
        "agent": result.agent,
        "prompt_version": config.PROMPT_VERSION[result.agent],
        "provider": result.provider,
        "model": result.model,
        "effort": result.effort,
        "status": result.status,
        "attempts": result.attempts,
        "error_code": result.error_code,
        "usage": {"input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens,
                  "cache_read_input_tokens": result.usage.cache_read_input_tokens,
                  "transport_retries": result.usage.transport_retries,
                  "latency_ms": result.usage.latency_ms, "estimated_cost_usd": round(cost, 6)},
        "output_summary": {"items": items, "dropped": sum(drop_reasons.values()), "drop_reasons": drop_reasons,
                           "warnings": [w["code"] for w in result.warnings]},
    }
