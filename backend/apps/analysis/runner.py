"""Exécution des runs en arrière-plan (README §16.10)."""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from pymongo.errors import DuplicateKeyError

from ai.context import RenderedDocument, document_text
from ai.orchestrator import AgentFailure, full_analysis, restructure
from ai.providers.router import get_router
from apps.analysis import service
from apps.documents import blocks as block_model
from apps.documents import service as documents
from config.env import get_env
from core import errors
from core.mongo import get_db, now

logger = logging.getLogger("docagent.runner")

STEPS = [("prepare", "Préparation"), ("analyzer", "Structure et sens"), ("writing", "Rédaction"),
         ("coherence", "Cohérence"), ("completeness", "Complétude"), ("verify", "Vérification"), ("score", "Score")]
STALE_AFTER = 120

_executor: ThreadPoolExecutor | None = None
_executor_lock = threading.Lock()


def _submit(function, *args):
    global _executor
    if get_env().analysis_sync:
        function(*args)
        return
    with _executor_lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=get_env().analysis_workers, thread_name_prefix="run")
    return _executor.submit(function, *args)


def recover_interrupted_runs():
    """Au démarrage : les runs sans signe de vie sont marqués interrompus."""
    try:
        get_db().analysis_runs.update_many(
            {"status": {"$in": ["queued", "running"]}, "heartbeat_at": {"$lt": now() - timedelta(seconds=STALE_AFTER)}},
            {"$set": {"status": "failed", "completed_at": now(),
                      "error": {"code": "RUN_INTERRUPTED", "message": "Traitement interrompu. Relancez-le."}},
             "$unset": {"active": ""}})
    except Exception:  # MongoDB indisponible au démarrage : signalé par /health/ready
        logger.warning("recovery skipped")


def ensure_ai_available():
    if not get_router().available():
        raise errors.LLMUnavailable()


def create_run(doc: dict, kind: str, *, options: dict, template_id=None, active: bool = True,
               steps: list | None = None, version_id=None) -> dict:
    timestamp = now()
    run = {
        "document_id": doc["_id"], "owner_id": doc["owner_id"], "kind": kind, "status": "queued",
        "input": {"version_id": version_id, "revision": doc["revision"], "word_count": doc["stats"]["words"],
                  "template_id": template_id, "language": doc.get("language"), "options": options},
        "steps": [{"key": k, "label": label, "status": "pending", "error_code": None} for k, label in (steps or [])],
        "result": None, "warnings": [], "error": None, "usage": service.usage_of([]), "providers": [],
        "heartbeat_at": timestamp, "created_at": timestamp, "started_at": None, "completed_at": None,
        "schema_version": 1,
    }
    if active:
        run["active"] = True
    try:
        run["_id"] = get_db().analysis_runs.insert_one(run).inserted_id
    except DuplicateKeyError as exc:
        raise errors.AnalysisRunning() from exc
    return run


def finish_run(run_id, status: str, *, result=None, error=None, traces=(), warnings=(), duration_ms=0):
    get_db().analysis_runs.update_one(
        {"_id": run_id},
        {"$set": {"status": status, "result": result, "error": error, "warnings": list(warnings),
                  "usage": service.usage_of(list(traces), duration_ms), "providers": service.providers_of(list(traces)),
                  "completed_at": now()},
         "$unset": {"active": ""}})


def _heartbeat(run_id, stop: threading.Event):
    while not stop.wait(15):
        get_db().analysis_runs.update_one({"_id": run_id}, {"$set": {"heartbeat_at": now()}})


def _guarded(run_id, work):
    """Exécute un run : signe de vie, et jamais d'exception perdue."""
    claimed = get_db().analysis_runs.update_one(
        {"_id": run_id, "status": "queued"},
        {"$set": {"status": "running", "started_at": now(), "heartbeat_at": now()}},
    )
    if not claimed.modified_count:
        return
    stop = threading.Event()
    beat = threading.Thread(target=_heartbeat, args=(run_id, stop), daemon=True)
    beat.start()
    try:
        work()
    except AgentFailure as exc:
        finish_run(run_id, "failed", error=_error(exc.code), traces=exc.traces)
    except errors.AppError as exc:
        finish_run(run_id, "failed", error={"code": exc.code, "message": exc.message})
    except Exception:
        logger.exception("run failed", extra={"run_id": str(run_id)})
        finish_run(run_id, "failed", error=_error("INTERNAL_ERROR"))
    finally:
        stop.set()


def _error(code: str) -> dict:
    messages = {
        "LLM_UNAVAILABLE": "Service IA indisponible. Vos modifications sont enregistrées.",
        "LLM_TIMEOUT": "Le fournisseur IA n'a pas répondu à temps.",
        "LLM_INVALID_OUTPUT": "La réponse de l'IA n'était pas exploitable.",
        "LLM_REFUSAL": "Le fournisseur IA a refusé de traiter ce contenu.",
        "LLM_PROVIDER_ERROR": "Le fournisseur IA a renvoyé une erreur.",
        "LLM_AUTH_FAILED": errors.LLMAuthFailed.message,
        "LLM_QUOTA_EXCEEDED": errors.LLMQuotaExceeded.message,
        "WORKFLOW_BUDGET_EXCEEDED": "La demande a atteint son budget d’appels. Scindez-la en demandes plus courtes.",
    }
    return {"code": code, "message": messages.get(code, "Une erreur inattendue est survenue.")}


# --- Analyse complète -------------------------------------------------------
def start_analysis(doc: dict, *, agents: list[str], template_id: str | None, kind: str = "full_analysis",
                   after=None) -> dict:
    limit = get_env().max_analysis_words
    if doc["stats"]["words"] > limit:
        raise errors.DocumentTooLong(f"L'analyse est limitée à {limit} mots.", max_words=limit)
    ensure_ai_available()
    run = create_run(doc, kind, options={"agents": agents}, template_id=template_id, steps=STEPS)
    try:
        if doc.get("last_snapshot_revision") != doc["revision"]:
            version = documents.snapshot(doc, "analysis_input", created_by="system")
            get_db().analysis_runs.update_one({"_id": run["_id"]}, {"$set": {"input.version_id": version["_id"]}})
    except Exception:
        finish_run(run["_id"], "failed", error=_error("INTERNAL_ERROR"))
        raise
    _submit(_guarded, run["_id"], lambda: execute_analysis(run, doc, agents, template_id, after))
    return run


def execute_analysis(run: dict, doc: dict, agents: list[str], template_id: str | None, after=None):
    db = get_db()
    started = time.monotonic()
    lock = threading.Lock()

    def on_step(key, status, error_code=None):
        with lock:
            db.analysis_runs.update_one(
                {"_id": run["_id"], "steps.key": key},
                {"$set": {"steps.$.status": status, "steps.$.error_code": error_code, "heartbeat_at": now()}})

    blocks = documents.blocks_of(doc)
    selected_template = template_id or doc.get("template_id")
    rendered = RenderedDocument(str(doc["_id"]), blocks, doc.get("language") or "fr", selected_template)
    rejected = {s["fingerprint"] for s in db.suggestions.find(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "status": "rejected"}, {"fingerprint": 1})}
    outcome = full_analysis(get_router(), rendered, template_id=selected_template,
                            agents=set(agents), rejected=rejected, on_step=on_step)
    service.record_agent_runs(outcome.traces, run_id=run["_id"], document_id=doc["_id"], owner_id=doc["owner_id"])

    # Le document a pu être supprimé pendant l'analyse.
    if not db.documents.find_one({"_id": doc["_id"], "owner_id": doc["owner_id"]}, {"_id": 1}):
        db.agent_runs.delete_many({"document_id": doc["_id"]})
        db.analysis_runs.delete_many({"document_id": doc["_id"]})
        return
    if outcome.status == "failed":
        finish_run(run["_id"], "failed", error=_error(outcome.error_code or "LLM_PROVIDER_ERROR"),
                   traces=outcome.traces, warnings=outcome.warnings)
        return

    on_step("score", "running")
    timestamp = now()
    # RC-8 : les suggestions en attente du run précédent sont remplacées.
    db.suggestions.update_many(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "status": "pending"},
        {"$set": {"status": "superseded", "updated_at": timestamp}})
    if outcome.suggestions:
        db.suggestions.insert_many([
            {**draft, "document_id": doc["_id"], "owner_id": doc["owner_id"], "analysis_run_id": run["_id"],
             "position": index, "created_at": timestamp, "updated_at": timestamp, "schema_version": 1}
            for index, draft in enumerate(outcome.suggestions)])

    by_family: dict[str, int] = {}
    for draft in outcome.suggestions:
        by_family[draft["family"]] = by_family.get(draft["family"], 0) + 1
    result = {
        "suggestion_counts": {"total": len(outcome.suggestions),
                              "dropped_by_verification": sum(outcome.dropped.values()), "by_family": by_family},
        "document_profile": outcome.document_profile,
        "template_id": outcome.template_id,
        "checklist": outcome.checklist,
    }
    flags = {"flags.injection_suspected": any(w["code"] == "PROMPT_INJECTION_SUSPECTED" for w in outcome.warnings)}
    db.documents.update_one(
        {"_id": doc["_id"], "revision": doc["revision"]},
        {"$set": {"last_analysis_run_id": run["_id"], "language": outcome.language,
                  "template_id": outcome.template_id, **flags}})
    # Le score a besoin du run terminé : on le clôt avant de calculer.
    finish_run(run["_id"], outcome.status, result=result, traces=outcome.traces, warnings=outcome.warnings)
    current = db.documents.find_one({"_id": doc["_id"]})
    health = service.refresh_health(current)
    db.analysis_runs.update_one(
        {"_id": run["_id"]},
        {"$set": {"result.health_score": {"global": health["global"], "band": health["band"]},
                  "usage.duration_ms": round((time.monotonic() - started) * 1000)}})
    on_step("score", "completed")
    if after:
        after(current)


# --- Restructuration ----------------------------------------------------------
def pending_conflicts(owner_id, document_id) -> list[str]:
    conflicts = []
    for s in get_db().suggestions.find({"document_id": document_id, "owner_id": owner_id, "status": "pending",
                                        "kind": "resolve_choice"}):
        values = list(dict.fromkeys(p["replacement"] for o in s["options"] for p in o["patches"]))
        conflicts.append(" ou ".join(values or [a["quote"] for a in s["anchors"]]))
    return conflicts


def user_answers(owner_id, document_id) -> list[str]:
    return [f"{s['question']['text']} {s['decision']['answer']}"
            for s in get_db().suggestions.find(
                {"document_id": document_id, "owner_id": owner_id, "status": "accepted", "kind": "question"})
            if (s.get("decision") or {}).get("answer")]


def build_proposal(doc: dict, template_id: str, run_id, use_answers: bool = True) -> tuple[dict, list]:
    blocks = documents.blocks_of(doc)
    rendered = RenderedDocument(str(doc["_id"]), blocks, doc.get("language") or "fr", template_id)
    proposal, record = restructure(
        get_router(), rendered, template_id, pending_conflicts(doc["owner_id"], doc["_id"]),
        user_answers(doc["owner_id"], doc["_id"]) if use_answers else [])

    new_blocks, source_map, placeholders = [], {}, []
    unsourced_by_index = {u["index"]: u["entities"] for u in proposal["unsourced"]}
    unsourced_items = []
    for index, item in enumerate(proposal["blocks"]):
        level = item["level"]
        if item["type"] == "heading":
            level = min(3, max(1, level or 2))
        elif item["type"] == "list_item":
            level = min(3, max(0, level or 0))
        else:
            level = None
        new = block_model.block(item["type"], item["text"], level=level)
        new_blocks.append(new)
        source_map[new["id"]] = item["source_block_ids"]
        if item["is_placeholder"]:
            placeholders.append({"block_id": new["id"], "text": item["text"]})
        if index in unsourced_by_index:
            unsourced_items.append({"block_id": new["id"], "entities": unsourced_by_index[index]})
    if not document_text(new_blocks).strip():
        raise errors.EmptyDocument()
    version = documents.insert_version(
        doc, kind="proposal", reason="ai_restructure", blocks=new_blocks, created_by="ai:structure",
        proposal={"status": "pending", "template_id": proposal["template_id"], "source_map": source_map,
                  "placeholders": placeholders, "coverage": proposal["coverage"], "unsourced_items": unsourced_items,
                  "notes": proposal["notes"], "analysis_run_id": run_id})
    return version, [record]


def start_restructure(doc: dict, template_id: str, use_answers: bool) -> dict:
    ensure_ai_available()
    run = create_run(doc, "restructure", options={"use_answers": use_answers}, template_id=template_id,
                     steps=[("structure", "Restructuration")])

    def work():
        get_db().analysis_runs.update_one({"_id": run["_id"], "steps.key": "structure"},
                                          {"$set": {"steps.$.status": "running"}})
        try:
            version, traces = build_proposal(doc, template_id, run["_id"], use_answers)
        except AgentFailure as exc:
            service.record_agent_runs(exc.traces, run_id=run["_id"], document_id=doc["_id"], owner_id=doc["owner_id"])
            get_db().analysis_runs.update_one(
                {"_id": run["_id"], "steps.key": "structure"},
                {"$set": {"steps.$.status": "failed", "steps.$.error_code": exc.code}})
            raise
        service.record_agent_runs(traces, run_id=run["_id"], document_id=doc["_id"], owner_id=doc["owner_id"])
        get_db().analysis_runs.update_one({"_id": run["_id"], "steps.key": "structure"},
                                          {"$set": {"steps.$.status": "completed"}})
        finish_run(run["_id"], "completed", result={"proposal_version_id": version["_id"]}, traces=traces)

    _submit(_guarded, run["_id"], work)
    return run
