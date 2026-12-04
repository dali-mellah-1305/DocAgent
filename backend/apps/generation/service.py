"""Appels synchrones : action ciblée, synthèse, assistant. Un run est enregistré pour la traçabilité."""

from ai.context import RenderedDocument
from ai.extraction import for_template, validate_schema
from ai.orchestrator import AgentFailure
from ai.templates_loader import get_template
from apps.analysis import runner
from apps.analysis import service as analysis
from apps.documents import service as documents
from core import errors
from core.mongo import get_db, now

_ERRORS = {
    "LLM_AUTH_FAILED": errors.LLMAuthFailed, "LLM_QUOTA_EXCEEDED": errors.LLMQuotaExceeded,
    "LLM_UNAVAILABLE": errors.LLMUnavailable, "LLM_TIMEOUT": errors.LLMTimeout,
    "LLM_INVALID_OUTPUT": errors.LLMInvalidOutput, "LLM_REFUSAL": errors.LLMRefused,
}


def rendered(doc: dict) -> RenderedDocument:
    return RenderedDocument(str(doc["_id"]), documents.blocks_of(doc), doc.get("language") or "fr",
                            doc.get("template_id"))


def extraction_schema(schema: dict | None, template_id: str | None) -> dict:
    if schema is None:
        template = get_template(template_id)
        if not template or not template.checklist:
            raise errors.ValidationFailed("Choisissez un modèle avec des champs ou fournissez un schéma d'extraction.")
        schema = for_template(template)
    try:
        validate_schema(schema)
    except ValueError as exc:
        raise errors.ValidationFailed(str(exc)) from exc
    return schema


def run_sync(doc: dict, kind: str, work):
    """work(run) renvoie (valeur à renvoyer, résultat à stocker, traces)."""
    runner.ensure_ai_available()
    run = runner.create_run(doc, kind, options={}, active=False)
    try:
        value, stored, traces = work(run)
    except AgentFailure as exc:
        analysis.record_agent_runs(exc.traces, run_id=run["_id"], document_id=doc["_id"], owner_id=doc["owner_id"])
        runner.finish_run(run["_id"], "failed", error={"code": exc.code, "message": "Échec de l'agent."},
                          traces=exc.traces)
        raise _ERRORS.get(exc.code, errors.LLMProviderError)() from exc
    except Exception:
        runner.finish_run(run["_id"], "failed", error={"code": "INTERNAL_ERROR", "message": "Erreur interne."})
        raise
    analysis.record_agent_runs(traces, run_id=run["_id"], document_id=doc["_id"], owner_id=doc["owner_id"])
    runner.finish_run(run["_id"], "completed", result=stored, traces=traces)
    return value, run["_id"]


def store_suggestions(doc: dict, run_id, items: list[dict]) -> list[dict]:
    if not items:
        return []
    timestamp = now()
    stored = [{**item, "document_id": doc["_id"], "owner_id": doc["owner_id"], "analysis_run_id": run_id,
               "position": index, "created_at": timestamp, "updated_at": timestamp, "schema_version": 1}
              for index, item in enumerate(items)]
    get_db().suggestions.insert_many(stored)
    return stored


def latest_summary(doc: dict) -> dict | None:
    run = get_db().analysis_runs.find_one(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "result.summary": {"$ne": None},
         "status": {"$in": ["completed", "partial"]}}, sort=[("created_at", -1)])
    return (run.get("result") or {}).get("summary") if run else None
