"""Health Score courant d'un document et traces d'agents."""

from datetime import timedelta

from apps.analysis import health_score
from apps.documents import service as documents
from config.env import get_env
from core.mongo import get_db, now, serialize


def latest_analysis(owner_id, document_id) -> dict | None:
    return get_db().analysis_runs.find_one(
        {"document_id": document_id, "owner_id": owner_id, "kind": "full_analysis",
         "status": {"$in": ["completed", "partial"]}},
        sort=[("created_at", -1), ("_id", -1)])


def current_checklist(owner_id, document_id, run: dict | None) -> list | None:
    """Checklist de la dernière analyse, mise à jour par les réponses de l'utilisateur."""
    checklist = (run or {}).get("result", {}).get("checklist")
    if not checklist:
        return None
    questions = list(get_db().suggestions.find(
        {"analysis_run_id": run["_id"], "owner_id": owner_id, "category": "missing_info"}))
    result = []
    for item in checklist:
        related = [q for q in questions if (q.get("question") or {}).get("checklist_item_id") == item["id"]]
        # Une réponse réelle (et non un marqueur) rend l'élément présent.
        answered = [q for q in related if q["status"] == "accepted" and (q.get("decision") or {}).get("answer")]
        status = item["status"]
        if answered:
            status = "present" if len(answered) == len(related) else "partial"
        result.append({**item, "status": status})
    return result


def health_for(doc: dict) -> dict:
    owner_id = doc["owner_id"]
    run = latest_analysis(owner_id, doc["_id"])
    pending = [{"id": str(s["_id"]), "category": s["category"], "severity": s["severity"]}
               for s in get_db().suggestions.find(
                   {"document_id": doc["_id"], "owner_id": owner_id, "status": "pending"},
                   {"category": 1, "severity": 1, "agent": 1})]
    checklist = current_checklist(owner_id, doc["_id"], run)
    result = health_score.compute(documents.blocks_of(doc), doc.get("language") or "fr", pending, checklist,
                                  analyzed=run is not None)
    result["computed_at"] = serialize(now())
    result["checklist"] = checklist
    result["basis"] = {
        "analysis_run_id": str(run["_id"]) if run else None,
        "analysis_revision": run["input"]["revision"] if run else None,
        "current_revision": doc["revision"],
        "analysis_outdated": bool(run) and run["input"]["revision"] != doc["revision"],
    }
    return result


def refresh_health(doc: dict) -> dict:
    result = health_for(doc)
    get_db().documents.update_one(
        {"_id": doc["_id"]},
        {"$set": {"health": {"global": result["global"], "band": result["band"], "computed_at": now()}}})
    return result


def record_agent_runs(traces: list[dict], *, run_id, document_id, owner_id):
    if not traces:
        return
    expires = now() + timedelta(days=get_env().agent_run_ttl_days)
    get_db().agent_runs.insert_many([
        {**t, "analysis_run_id": run_id, "document_id": document_id, "owner_id": owner_id, "created_at": now(),
         "expires_at": expires, "schema_version": 1} for t in traces])


def usage_of(traces: list[dict], duration_ms: int = 0) -> dict:
    total = {"llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
             "estimated_cost_usd": 0.0, "duration_ms": duration_ms, "transport_retries": 0}
    for t in traces:
        total["llm_calls"] += t["attempts"]
        total["transport_retries"] += t["usage"].get("transport_retries", 0)
        for key in ("input_tokens", "output_tokens", "cache_read_input_tokens", "estimated_cost_usd"):
            total[key] += t["usage"][key]
    total["estimated_cost_usd"] = round(total["estimated_cost_usd"], 4)
    return total


def providers_of(traces: list[dict]) -> list[dict]:
    seen = {(t["provider"], t["model"]) for t in traces if t["status"] == "completed"}
    return [{"provider": p, "model": m} for p, m in sorted(seen)]
