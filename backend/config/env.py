"""Configuration typée, lue au démarrage (README §16.15 et §25)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
PLACEHOLDER = "change-me"


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT / ".env"), extra="ignore")

    app_env: Literal["dev", "test", "demo", "prod"] = "dev"
    django_secret_key: str = PLACEHOLDER
    django_debug: bool = False
    django_allowed_hosts: str = "localhost,127.0.0.1,backend,testserver"
    log_level: str = "INFO"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "docagent"

    jwt_secret: str = PLACEHOLDER
    jwt_access_ttl_minutes: int = 720

    llm_provider: Literal["anthropic", "gemini", "ollama", "mock"] = "anthropic"
    llm_fallback_provider: Literal["", "ollama"] = ""
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    anthropic_fallbacks: Literal["default", "off"] = "default"
    gemini_api_key: SecretStr = SecretStr("")
    gemini_api_key_2: SecretStr = SecretStr("")
    gemini_api_key_3: SecretStr = SecretStr("")
    gemini_api_key_4: SecretStr = SecretStr("")
    gemini_api_key_5: SecretStr = SecretStr("")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", pattern=r"^[a-zA-Z0-9._-]+$")
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = ""
    llm_timeout_seconds: float = 90
    llm_max_output_tokens: int = 16000
    llm_price_input_per_mtok: float = 4
    llm_price_output_per_mtok: float = 20

    ai_store_raw_io: bool = False
    agentic_enabled: bool = True

    max_upload_mb: int = 10
    max_document_words: int = 20000
    max_analysis_words: int = 10000
    max_pdf_pages: int = 100
    analysis_workers: int = 4
    analysis_sync: bool = False  # tests uniquement : exécute les runs dans le thread appelant

    public_app_url: str = "http://localhost:5173"

    document_retention_days: int = 0
    agent_run_ttl_days: int = 30

    cors_allowed_origins: str = ""

    @model_validator(mode="after")
    def _check(self):
        if self.app_env in ("demo", "prod"):
            if self.llm_provider == "mock":
                raise ValueError("LLM_PROVIDER=mock est interdit lorsque APP_ENV=demo ou prod")
            if self.ai_store_raw_io:
                raise ValueError("AI_STORE_RAW_IO est interdit lorsque APP_ENV=demo ou prod")
            for name in ("django_secret_key", "jwt_secret"):
                value = getattr(self, name)
                if value.startswith(PLACEHOLDER) or len(value) < 32:
                    raise ValueError(f"{name.upper()} doit être un secret aléatoire d'au moins 32 caractères")
        if "ollama" in (self.llm_provider, self.llm_fallback_provider) and not self.ollama_model:
            raise ValueError("OLLAMA_MODEL est requis lorsque le fournisseur Ollama est utilisé")
        return self


@lru_cache
def get_env() -> Env:
    return Env()
