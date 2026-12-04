"""Contrat d'intégration v1 (README §22.3)."""

from concurrent.futures import TimeoutError

from pymongo.errors import DuplicateKeyError

from ai import config, extraction
from ai.context import document_text
from ai.language import detect_language
from ai.orchestrator import AgentFailure, summarize
from ai.providers.router import get_router
from apps.analysis import runner
from apps.analysis import service as analysis
from apps.documents import blocks as block_model
from apps.documents import exporters, segmentation
from apps.documents import service as documents
from apps.generation import service as generation
from config.env import get_env
from core import errors
from core.mongo import get_db, serialize

AGENTS = ["writing", "coherence", "completeness"]


def start_job(owner_id, project_id, payload) -> dict:
    source = payload.document
    tasks = list(dict.fromkeys(payload.tasks))
    schema = (generation.extraction_schema(payload.options.extraction_schema, source.template_id)
              if "extract" in tasks else None)
    blocks = segmentation.from_content(source.content, source.format)
    if not document_text(blocks).strip():
        raise errors.EmptyDocument()
    documents.check_length(blocks)
    words = block_model.stats(blocks)["words"]
    limit = get_env().max_analysis_words
    if words > limit:
        raise errors.DocumentTooLong(f"Le traitement IA est limité à {limit} mots.", max_words=limit)
    runner.ensure_ai_available()
    db = get_db()
    ref = payload.external_ref
    existing = db.documents.find_one(
        {"owner_id": owner_id, "project_id": project_id, "external_ref": ref}) if ref else None
    language = source.language or detect_language(document_text(blocks))
    doc = existing
    if doc is None:
        try:
            doc, _ = documents.create_document(
                owner_id, blocks, title=source.title, project_id=project_id, template_id=source.template_id,
                language=language, external_ref=ref,
                source={"kind": "integration", "import_report": {"warnings": []}})
        except DuplicateKeyError as exc:
            raise errors.AnalysisRunning() from exc
    job = runner.create_run(doc, "integration", options={"tasks": tasks}, template_id=source.template_id)
    try:
        if existing:
            documents.snapshot(existing, "before_restore", created_by="system")
            doc = documents.update_document(
                owner_id, existing["_id"], revision=existing["revision"], blocks=blocks, title=source.title,
                template_id=source.template_id, language=language)
            db.analysis_runs.update_one(
                {"_id": job["_id"]},
                {"$set": {"input.revision": doc["revision"], "input.word_count": words, "input.language": language}})
        future = runner._submit(runner._guarded, job["_id"], lambda: _execute(job, doc, tasks, source.template_id, schema))
    except errors.AppError as exc:
        runner.finish_run(job["_id"], "failed", error={"code": exc.code, "message": exc.message})
        raise
    except Exception:
        runner.finish_run(job["_id"], "failed", error={"code": "INTERNAL_ERROR", "message": "Erreur interne."})
        raise
    if future is not None and payload.mode == "sync" and words <= 2500:
        try:
            future.result(timeout=config.SYNC_TIMEOUT_S)
        except TimeoutError:
            pass  # Le traitement se poursuit et reste consultable via poll_url.
    return db.analysis_runs.find_one({"_id": job["_id"]})


def _execute(job: dict, doc: dict, tasks, template_id, schema):
    db = get_db()
    owner_id = doc["owner_id"]
    result: dict = {"analysis_run_id": None, "summary": None, "proposal_version_id": None}
    traces: list = []
    warnings: list = []
    done, failed = 0, []
    partial = False

    if "analyze" in tasks:
        run = runner.create_run(doc, "full_analysis", options={"agents": AGENTS}, template_id=template_id,
                                steps=runner.STEPS, active=False)
        runner._guarded(run["_id"], lambda: runner.execute_analysis(run, doc, AGENTS, template_id))
        finished = db.analysis_runs.find_one({"_id": run["_id"]})
        if not finished:  # le document et ses traitements ont été supprimés
            return
        result["analysis_run_id"] = run["_id"]
        warnings += finished["warnings"]
        if finished["status"] == "failed":
            failed.append(finished["error"])
        else:
            done += 1
            result["health_score"] = analysis.health_for(doc)
            if finished["status"] == "partial":
                partial = True
                warnings.append({"code": "ANALYSIS_PARTIAL", "message": "Certains agents ont échoué."})
        analyzed_template = (finished.get("result") or {}).get("template_id")
        template_id = template_id or analyzed_template

    if "summarize" in tasks:
        try:
            summary, _, record = summarize(get_router(), generation.rendered(doc),
                                           runner.pending_conflicts(owner_id, doc["_id"]))
            result["summary"] = summary
            traces.append(record)
            done += 1
        except AgentFailure as exc:
            traces += exc.traces
            failed.append({"code": exc.code, "message": "La synthèse a échoué."})

    if "restructure" in tasks:
        try:
            template = template_id or doc.get("template_id") or "free_text"
            version, records = runner.build_proposal(doc, template, job["_id"])
            result["proposal_version_id"] = version["_id"]
            traces += records
            done += 1
        except AgentFailure as exc:
            traces += exc.traces
            failed.append({"code": exc.code, "message": "La restructuration a échoué."})

    if schema is not None:
        try:
            result["extraction"], record = extraction.extract(get_router(), generation.rendered(doc), schema)
            traces.append(record)
            done += 1
        except AgentFailure as exc:
            traces += exc.traces
            failed.append({"code": exc.code, "message": "L'extraction a échoué."})

    analysis.record_agent_runs(traces, run_id=job["_id"], document_id=doc["_id"], owner_id=owner_id)
    if failed and not done:
        status = "failed"
    else:
        status = "partial" if failed or partial else "completed"
    warnings += [{"code": f["code"], "message": f["message"]} for f in failed]
    runner.finish_run(job["_id"], status, result=result, error=failed[0] if status == "failed" else None,
                      traces=traces, warnings=warnings)


def job_response(job: dict) -> dict:
    db = get_db()
    doc = db.documents.find_one({"_id": job["document_id"], "owner_id": job["owner_id"]})
    if not doc:
        raise errors.NotFound()
    result = job.get("result") or {}
    response = {
        "job_id": job["_id"], "status": job["status"], "document_id": doc["_id"],
        "workspace_url": f"{get_env().public_app_url.rstrip('/')}/documents/{doc['_id']}",
        "warnings": job["warnings"], "error": job["error"], "health_score": result.get("health_score"), "issues": [],
        "missing_information": [], "summary": result.get("summary"), "structured_document": None,
        "extraction": result.get("extraction"), "proposed_content": None, "usage": job["usage"],
    }
    if run_id := result.get("analysis_run_id"):
        run = db.analysis_runs.find_one({"_id": run_id})
        for s in db.suggestions.find({"analysis_run_id": run_id, "owner_id": job["owner_id"]}).sort("position", 1):
            if s["category"] == "missing_info" and s.get("question"):
                item = s["question"]
                response["missing_information"].append(
                    {"item_id": item.get("checklist_item_id"), "label": s["explanation"], "question": item["text"],
                     "answer_type": item["answer_type"]})
                continue
            response["issues"].append(
                {"id": s["_id"], "family": s["family"], "category": s["category"], "severity": s["severity"],
                 "message": s["explanation"], "quote": s["anchors"][0]["quote"],
                 "block_id": s["anchors"][0]["block_id"], "replacement": s.get("replacement"),
                 "options": [o["label"] for o in s.get("options") or []]})
        if run:
            if response["health_score"] is None:
                response["health_score"] = (run.get("result") or {}).get("health_score")
            usage = dict(job["usage"])
            for key, value in run["usage"].items():
                usage[key] = usage.get(key, 0) + value
            response["usage"] = usage
    if version_id := result.get("proposal_version_id"):
        version = db.document_versions.find_one({"_id": version_id, "owner_id": job["owner_id"]})
        if version:
            markdown = exporters.to_markdown(version["blocks"])
            response["structured_document"] = {
                "blocks": version["blocks"], "markdown": markdown,
                "placeholders": version["proposal"]["placeholders"], "coverage": version["proposal"]["coverage"]}
            response["proposed_content"] = markdown
    return serialize(response)
