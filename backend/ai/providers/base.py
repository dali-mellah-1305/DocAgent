"""Interface unique des fournisseurs LLM (README §17.9)."""

import copy
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMRequest:
    system: str
    messages: list[dict]
    effort: str = "medium"
    max_output_tokens: int = 16000
    timeout_s: float = 90.0
    agent: str = ""  # utilisé pour la trace et par le simulateur


@dataclass
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    latency_ms: int = 0
    transport_retries: int = 0


@dataclass
class LLMResult[T: BaseModel]:
    parsed: T
    raw_text: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    stop_reason: str = "end_turn"
    provider: str = ""
    model: str = ""


class LLMError(Exception):
    code = "LLM_PROVIDER_ERROR"
    transient = False

    def __init__(self, message: str, *, usage: LLMUsage | None = None):
        super().__init__(message)
        self.usage = usage


class LLMUnavailable(LLMError):
    code = "LLM_UNAVAILABLE"
    transient = True


class LLMTimeout(LLMError):
    code = "LLM_TIMEOUT"
    transient = True


class LLMAuthentication(LLMError):
    code = "LLM_AUTH_FAILED"


class LLMQuota(LLMUnavailable):
    code = "LLM_QUOTA_EXCEEDED"


class LLMRefusal(LLMError):
    code = "LLM_REFUSAL"


class LLMTruncated(LLMError):
    code = "LLM_INVALID_OUTPUT"


class LLMInvalidOutput(LLMError):
    code = "LLM_INVALID_OUTPUT"

    def __init__(self, message: str, raw_text: str = "", usage: LLMUsage | None = None):
        super().__init__(message, usage=usage or LLMUsage())
        self.raw_text = raw_text


class LLMProvider(Protocol):
    name: str
    model: str

    def available(self) -> bool: ...

    def generate_structured(self, req: LLMRequest, output_model: type[T]) -> LLMResult[T]: ...


_UNSUPPORTED = {"minLength", "maxLength", "minItems", "maxItems", "pattern", "default", "title", "minimum",
                "maximum", "format"}


def strict_schema(model: type[BaseModel]) -> dict:
    """JSON Schema accepté par le décodage contraint : objets fermés, tout requis.

    Les contraintes retirées restent vérifiées par Pydantic à la réception.
    """
    schema = copy.deepcopy(model.model_json_schema())

    def walk(node, is_property_map=False):
        if isinstance(node, dict):
            if not is_property_map:
                for key in _UNSUPPORTED:
                    node.pop(key, None)
                if node.get("type") == "object" or "properties" in node:
                    node["additionalProperties"] = False
                    node["required"] = list(node.get("properties", {}))
            for key, value in node.items():
                walk(value, is_property_map=(not is_property_map and key in ("properties", "$defs")))
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return schema
