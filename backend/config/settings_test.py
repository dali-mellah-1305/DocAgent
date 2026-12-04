"""Réglages de test : l'environnement est fixé avant l'import des réglages normaux."""

import os

os.environ.update(
    APP_ENV="test",
    LLM_PROVIDER="mock",
    LLM_FALLBACK_PROVIDER="",
    ANALYSIS_SYNC="true",
    MONGODB_DB="docagent_test",
    DJANGO_SECRET_KEY="test-secret-key-not-for-production-0123456789",
    JWT_SECRET="test-jwt-secret-not-for-production-0123456789",
)
os.environ.setdefault("MONGODB_URI", "mongodb://127.0.0.1:27017/?serverSelectionTimeoutMS=3000")

from config.settings import *  # noqa: E402, F403
