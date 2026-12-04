"""Runs agentiques persistés avec le pool de threads et le suivi MongoDB existants."""

import threading
import time

from pymongo.errors import DuplicateKeyError

from ai.consolidation import consolidate
from ai.intent import MAX_CALLS, make_plan, understand
from ai.orchestrator import AgentFailure
from ai.providers.base import LLMError
from ai.providers.router import get_router
from ai.verification.injection import suspicious_blocks
from apps.analysis import runner
from apps.analysis import service as analysis
from apps.documents import service as documents
from apps.generation import service as generation
from apps.workflows.operations import execute, source_for
from config.env import get_env
from core import errors
from core.mongo import get_db, now

STEPS = [("intent", "Comprendre la demande"), ("plan", "Définir la portée"), ("validate", "Vérifier les résultats")]


class WorkflowBudgetExceeded(LLMError):
    code = "WORKFLOW_BUDGET_EXCEEDED"


class BudgetedRouter:
    def __init__(self, router, remaining: int):
        self.router = router
        self.name = router.name
        self.model = router.model
        self.remaining = remaining
        self.lock = threading.Lock()

    def generate_structured(self, request, output_model):
        with self.lock:
            if self.remaining <= 0:
                raise WorkflowBudgetExceeded("Budget d’appels de la demande épuisé.")
            self.remaining -= 1
        return self.router.generate_structured(request, output_model)


def owned_run(owner_id, run_id):
    run = get_db().analysis_runs.find_one({"_id": run_id, "owner_id": owner_id, "kind": "agent_workflow"})
    if not run:
        raise errors.NotFound("Demande introuvable.")
    return run


def _conversation(doc, conversation_id):
    db = get_db()
    query = {"document_id": doc["_id"], "owner_id": doc["owner_id"]}
    if conversation_id:
        conversation = db.conversations.find_one({**query, "_id": conversation_id})
        if not conversation:
            raise errors.NotFound("Conversation introuvable.")
        return conversation["_id"]
    latest = db.conversations.find_one(query, sort=[("updated_at", -1)])
    if latest:
        return latest["_id"]
    return db.conversations.insert_one({
        **query, "title": "Assistant DocAgent", "message_count": 0,
        "updated_at": now(), "created_at": now(), "last_message_at": None, "schema_version": 1,
    }).inserted_id


def _references(doc, ids):
    refs = list(dict.fromkeys(ids))
    if doc["_id"] in refs:
        raise errors.ValidationFailed("Le document en cours ne peut pas être ajouté comme sa propre référence.")
    by_id = {item["_id"]: item for item in get_db().documents.find(
        {"_id": {"$in": refs}, "owner_id": doc["owner_id"], "project_id": doc["project_id"]},
    )}
    if len(refs) != len(by_id):
        raise errors.NotFound("Document de référence introuvable.")
    return [by_id[item] for item in refs]


def start(doc, prompt, mode, selection, conversation_id, *, plan_only=False, source_ids=()):
    runner.ensure_ai_available()
    sources = [{"id": item["_id"], "revision": item["revision"]} for item in _references(doc, source_ids)] if source_ids else []
    conversation_id = _conversation(doc, conversation_id)
    run = runner.create_run(doc, "agent_workflow",
                            options={"mode": mode, "has_prompt": bool(prompt), "plan_only": plan_only}, steps=STEPS)
    db = get_db()
    try:
        timestamp = now()
        common = {"document_id": doc["_id"], "owner_id": doc["owner_id"], "conversation_id": conversation_id,
                  "analysis_run_id": run["_id"], "created_at": timestamp, "status": "ok", "schema_version": 1}
        user_id, message_id = db.messages.insert_many([
            {**common, "role": "user", "content": prompt or mode, "selection": selection},
            {**common, "role": "assistant", "content": "", "response_type": "workflow"},
        ]).inserted_ids
        db.conversations.update_one({"_id": conversation_id, "owner_id": doc["owner_id"]},
                                    {"$inc": {"message_count": 2},
                                     "$set": {"updated_at": timestamp, "last_message_at": timestamp}})
        db.analysis_runs.update_one({"_id": run["_id"]}, {"$set": {"workflow": {
            "conversation_id": conversation_id, "request_id": user_id, "message_id": message_id,
            "plan": [], "interrupt": None, "policy_adjustments": [], "cancel_requested": False,
            "references": sources,
        }}})
        _schedule(run["_id"], doc["owner_id"])
    except Exception:
        runner.finish_run(run["_id"], "failed", error=runner._error("INTERNAL_ERROR"))
        raise
    return {"run_id": run["_id"], "status": "queued", "conversation_id": conversation_id, "message_id": message_id}


def _schedule(run_id, owner_id):
    runner._submit(runner._guarded, run_id, lambda: _work(owned_run(owner_id, run_id)))


def _step(run_id, key, status, code=None):
    get_db().analysis_runs.update_one({"_id": run_id, "steps.key": key},
                                     {"$set": {"steps.$.status": status, "steps.$.error_code": code}})


def _cancelled(run_id):
    db = get_db()
    run = db.analysis_runs.find_one({"_id": run_id}, {"workflow.cancel_requested": 1})
    return not run or run.get("workflow", {}).get("cancel_requested", False)


def _work(run):
    started = time.monotonic()
    db = get_db()
    run_id, owner_id, workflow = run["_id"], run["owner_id"], run["workflow"]

    def duration_ms():
        return run["usage"].get("duration_ms", 0) + round((time.monotonic() - started) * 1000)

    def finish(status, **kwargs):
        runner.finish_run(run_id, status, duration_ms=duration_ms(), **kwargs)

    doc = documents.get_document(owner_id, run["document_id"])
    if doc["revision"] != run["input"]["revision"]:
        raise errors.RevisionConflict("Le document a changé. Relancez la demande sur la révision actuelle.")
    linked = workflow.get("references") or []
    reference_docs = _references(doc, [item["id"] for item in linked]) if linked else []
    if any(item["revision"] != meta["revision"] for item, meta in zip(reference_docs, linked, strict=True)):
        raise errors.RevisionConflict("Une référence a changé. Relancez la demande pour consulter la version actuelle.")
    references = [source_for(item) for item in reference_docs]
    options = run["input"]["options"]
    request = db.messages.find_one({"_id": workflow["request_id"], "owner_id": owner_id})
    history = list(db.messages.find({"conversation_id": workflow["conversation_id"], "owner_id": owner_id,
                                    "_id": {"$lt": request["_id"]}, "status": "ok",
                                    "content": {"$ne": ""}}).sort("_id", -1).limit(10))[::-1]
    last_answer = next((item for item in reversed(history) if item["role"] == "assistant"), {})
    prompt = request["content"] if not options["mode"] or options.get("has_prompt") else ""
    if replies := workflow.get("replies"):
        prompt = "\n".join([prompt, *(f"Précision : {reply}" for reply in replies)]).strip()
    selection = request.get("selection")
    rendered = generation.rendered(doc)
    earlier_records = list(db.agent_runs.find({"analysis_run_id": run_id, "owner_id": owner_id}))
    remaining = MAX_CALLS + 1 - sum(record["attempts"] for record in earlier_records)
    router = BudgetedRouter(get_router(), remaining)
    warnings = ([{"code": "PROMPT_INJECTION_SUSPECTED",
                  "message": "Des instructions dans le document ont été traitées comme du texte."}]
                if suspicious_blocks(rendered.blocks) else [])
    if _cancelled(run_id):
        finish("cancelled")
        return
    _step(run_id, "intent", "running")
    try:
        intent, records = understand(router, prompt, rendered, selection, options["mode"],
                                     last_answer.get("workflow_summary", False))
    except AgentFailure as exc:
        _step(run_id, "intent", "failed", exc.code)
        analysis.record_agent_runs(exc.traces, run_id=run_id, document_id=doc["_id"], owner_id=owner_id)
        finish("failed", error=runner._error(exc.code), traces=[*earlier_records, *exc.traces])
        return
    _step(run_id, "intent", "completed")
    _step(run_id, "plan", "running")
    plan = make_plan(intent, rendered, prompt, selection, options["mode"], get_env().max_analysis_words,
                     references=bool(references))
    _step(run_id, "plan", "completed")
    db.analysis_runs.update_one({"_id": run_id}, {"$set": {
        "workflow.plan": [step.public() for step in plan.steps],
        "workflow.detail_level": plan.detail, "workflow.policy_adjustments": plan.adjustments,
    }})
    if plan.clarification:
        analysis.record_agent_runs(records, run_id=run_id, document_id=doc["_id"], owner_id=owner_id)
        db.analysis_runs.update_one({"_id": run_id, "status": "running", "workflow.cancel_requested": False},
                                    {"$set": {"status": "awaiting_input", "warnings": warnings,
                                              "usage": analysis.usage_of([*earlier_records, *records], duration_ms()),
                                              "workflow.interrupt": {"type": "clarification", "question": plan.clarification}},
                                     "$unset": {"active": ""}})
        if _cancelled(run_id):
            finish("cancelled", traces=[*earlier_records, *records])
        return
    if options["plan_only"]:
        analysis.record_agent_runs(records, run_id=run_id, document_id=doc["_id"], owner_id=owner_id)
        finish("cancelled" if _cancelled(run_id) else "completed",
               result={"channels": []}, traces=[*earlier_records, *records], warnings=warnings)
        return
    steps = [*STEPS[:2], *((f"op_{index}", step.label) for index, step in enumerate(plan.steps)), STEPS[-1]]
    db.analysis_runs.update_one({"_id": run_id}, {"$set": {"steps": [
        {"key": key, "label": label, "status": "completed" if key in {"intent", "plan"} else "pending",
         "error_code": None} for key, label in steps
    ]}})
    drafts, reports, summaries, answers, failed, retrieval = [], [], [], [], [], []
    proposal = None
    for index, step in enumerate(plan.steps):
        if _cancelled(run_id):
            break
        key = f"op_{index}"
        _step(run_id, key, "running")
        try:
            outcome = execute(router, doc, step, prompt, history, run_id, plan.detail, references)
        except (AgentFailure, errors.AppError) as exc:
            records.extend(getattr(exc, "traces", []))
            error = {"code": exc.code, "message": exc.message} if isinstance(exc, errors.AppError) else runner._error(exc.code)
            failed.append(error)
            _step(run_id, key, "failed", exc.code)
            if exc.code in {"LLM_AUTH_FAILED", "LLM_QUOTA_EXCEEDED", "LLM_UNAVAILABLE", "WORKFLOW_BUDGET_EXCEEDED"}:
                break
            continue
        _step(run_id, key, "completed")
        drafts.extend(outcome.suggestions)
        records.extend(outcome.records)
        warnings.extend(outcome.warnings)
        if outcome.report is not None:
            reports.append(outcome.report)
        if outcome.summary is not None:
            summaries.append(outcome.summary)
        if outcome.answer is not None:
            answers.append(outcome.answer)
        if outcome.retrieval is not None:
            retrieval.append(outcome.retrieval)
        proposal = outcome.proposal_version_id or proposal
    analysis.record_agent_runs(records, run_id=run_id, document_id=doc["_id"], owner_id=owner_id)
    if _cancelled(run_id):
        if proposal:
            db.document_versions.delete_one({"_id": proposal, "owner_id": owner_id,
                                             "proposal.analysis_run_id": run_id, "proposal.status": "pending"})
        finish("cancelled", traces=[*earlier_records, *records])
        return
    _step(run_id, "validate", "running")
    current = documents.get_document(owner_id, doc["_id"])
    if current["revision"] != doc["revision"] and drafts:
        warnings.append({"code": "REVISION_CONFLICT", "message": "Le document a changé. Relancez les corrections."})
        drafts = []
    # L'exécution écrit des suggestions, jamais le document.
    rejected = {item["fingerprint"] for item in db.suggestions.find(
        {"document_id": doc["_id"], "owner_id": owner_id, "status": "rejected"}, {"fingerprint": 1})}
    dropped = {}
    order = {block["id"]: index for index, block in enumerate(rendered.blocks)}
    stored = generation.store_suggestions(doc, run_id, consolidate(drafts, rejected, order, dropped))
    result = {
        "suggestion_ids": [item["_id"] for item in stored],
        "reports": reports, "summaries": summaries, "summary": summaries[-1] if summaries else None,
        "answers": answers, "proposal_version_id": proposal, "dropped": dropped, "retrieval": retrieval,
    }
    result["channels"] = [name for name, value in (
        ("suggestions", stored), ("report", reports), ("summary", summaries),
        ("answer", answers), ("proposal", proposal),
    ) if value]
    warnings.extend(failed)
    _step(run_id, "validate", "completed")
    status = "partial" if failed and result["channels"] else "failed" if failed else "completed"
    answer_text = "\n".join(a["content"] for a in answers)
    summary_text = "\n".join(item["text"] for part in summaries for item in part["executive_summary"])
    db.messages.update_one({"_id": workflow["message_id"], "owner_id": owner_id},
                           {"$set": {"content": summary_text or answer_text,
                                     "workflow_summary": bool(summaries)}})
    finish(status, result=result, error=failed[0] if status == "failed" else None,
           traces=[*earlier_records, *records], warnings=warnings)


def resume(run, answer):
    db = get_db()
    run_id = run["_id"]
    if len(run["workflow"].get("replies", [])) >= 2:
        raise errors.RunStateConflict("Cette demande a déjà atteint le nombre maximal de précisions.")
    try:
        chosen = db.analysis_runs.update_one(
            {"_id": run_id, "owner_id": run["owner_id"], "status": "awaiting_input"},
            {"$set": {"active": True, "status": "queued",
                      "workflow.interrupt": None, "heartbeat_at": now()},
             "$push": {"workflow.replies": answer}},
        )
    except DuplicateKeyError as exc:
        raise errors.AnalysisRunning() from exc
    if not chosen.modified_count:
        raise errors.RunStateConflict()
    _schedule(run_id, run["owner_id"])
    return {"run_id": run_id, "status": "queued"}


def cancel(run):
    db = get_db()
    run_id, owner_id = run["_id"], run["owner_id"]
    cancelled = db.analysis_runs.update_one(
        {"_id": run_id, "owner_id": owner_id, "status": {"$in": ["queued", "awaiting_input"]}},
        {"$set": {"status": "cancelled", "completed_at": now(), "workflow.cancel_requested": True,
                  "workflow.interrupt": None}, "$unset": {"active": ""}},
    )
    if cancelled.modified_count:
        return {"status": "cancelled", "cancel_requested": True}
    pending = db.analysis_runs.update_one({"_id": run_id, "owner_id": owner_id, "status": "running"},
                                          {"$set": {"workflow.cancel_requested": True}})
    if not pending.matched_count:
        raise errors.RunStateConflict()
    return {"status": "running", "cancel_requested": True}
