"""Retours 👍/👎 sur les réponses de l'assistant.

Chaque retour garde un instantané de la demande, de la réponse et du jugement : il reste lisible
après l'expiration des traces d'agents et sert à repérer les cas à ajouter au corpus d'évaluation
(``export_feedback``). Il est supprimé avec le document ou le compte.
"""

from core import errors
from core.mongo import get_db, now

FINISHED = {"completed", "partial", "failed"}
MAX_OUTPUT_CHARS = 8000
MAX_SUGGESTIONS = 30


def public(item: dict | None) -> dict | None:
    if not item:
        return None
    return {"rating": item["rating"], "comment": item.get("comment"), "updated_at": item["updated_at"]}


def of_run(owner_id, run_id) -> dict | None:
    return public(get_db().feedback.find_one({"analysis_run_id": run_id, "owner_id": owner_id}))


def output_text(run: dict) -> str:
    """Ce que l'utilisateur a vu : réponses, synthèses, rapports, corrections proposées."""
    result = run.get("result") or {}
    parts = [answer.get("content") or "" for answer in result.get("answers") or []]
    for summary in result.get("summaries") or []:
        for items in summary.values():
            for item in items if isinstance(items, list) else []:
                if isinstance(item, dict) and item.get("text"):
                    parts.append(f"- {item['text']}")
    for report in result.get("reports") or []:
        parts.append(report.get("title") or "")
        parts += [f"{field['path']} : {field['value']}" for field in report.get("fields") or []
                  if field.get("status") == "found"]
        parts += [f"- {item['text']}" for item in report.get("items") or [] if item.get("text")]
        parts.append(report.get("message") or "")
    ids = (result.get("suggestion_ids") or [])[:MAX_SUGGESTIONS]
    for item in get_db().suggestions.find({"_id": {"$in": ids}, "owner_id": run["owner_id"]},
                                          {"original": 1, "replacement": 1, "explanation": 1}):
        parts.append(f"« {item.get('original')} » → « {item.get('replacement')} » {item.get('explanation') or ''}")
    if error := run.get("error"):
        parts.append(f"Erreur : {error.get('message') or error.get('code')}")
    return "\n".join(part.strip() for part in parts if part and part.strip())[:MAX_OUTPUT_CHARS]


def save(run: dict, rating: str, comment: str | None) -> dict:
    if run["status"] not in FINISHED:
        raise errors.RunStateConflict("Attendez la fin de la demande pour donner votre avis.")
    db = get_db()
    owner_id, workflow = run["owner_id"], run.get("workflow") or {}
    request = db.messages.find_one({"_id": workflow.get("request_id"), "owner_id": owner_id},
                                   {"content": 1, "selection": 1}) or {}
    versions = {record["agent"]: record.get("prompt_version") for record in db.agent_runs.find(
        {"analysis_run_id": run["_id"], "owner_id": owner_id}, {"agent": 1, "prompt_version": 1})}
    timestamp = now()
    snapshot = {
        "document_id": run["document_id"], "rating": rating, "comment": comment or None,
        "prompt": request.get("content") or "", "replies": workflow.get("replies") or [],
        "selection": bool(request.get("selection")),
        "mode": ((run.get("input") or {}).get("options") or {}).get("mode"),
        "plan": workflow.get("plan") or [], "policy_adjustments": workflow.get("policy_adjustments") or [],
        "status": run["status"], "output": output_text(run), "providers": run.get("providers"),
        "prompt_versions": versions, "updated_at": timestamp,
    }
    db.feedback.update_one({"analysis_run_id": run["_id"], "owner_id": owner_id},
                           {"$set": snapshot, "$setOnInsert": {"created_at": timestamp}}, upsert=True)
    return public(snapshot)


def remove(run: dict):
    get_db().feedback.delete_one({"analysis_run_id": run["_id"], "owner_id": run["owner_id"]})
