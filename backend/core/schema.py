"""Collections, validateurs $jsonSchema et index (README §19.4). Idempotent."""

from pymongo import ASCENDING, DESCENDING


def _validator(required: list[str], enums: dict[str, list] | None = None) -> dict:
    properties = {"owner_id": {"bsonType": "objectId"}} if "owner_id" in required else {}
    for name, values in (enums or {}).items():
        properties[name] = {"enum": values}
    schema = {"bsonType": "object", "required": required}
    if properties:
        schema["properties"] = properties
    return {"$jsonSchema": schema}


VALIDATORS = {
    "users": _validator(["email", "password_hash", "display_name", "role"], {"role": ["user", "admin"]}),
    "projects": _validator(["owner_id", "name", "is_default", "api_keys"]),
    "documents": _validator(["owner_id", "project_id", "title", "content", "revision", "stats"]),
    "document_versions": _validator(["owner_id", "document_id", "number", "kind", "reason", "blocks"],
                                    {"kind": ["snapshot", "proposal"]}),
    "analysis_runs": _validator(
        ["owner_id", "document_id", "kind", "status"],
        {"kind": ["full_analysis", "targeted_action", "chat_message", "summary", "restructure", "extraction",
                  "integration", "agent_workflow"],
         "status": ["queued", "running", "awaiting_input", "completed", "partial", "failed", "cancelled"]}),
    "suggestions": _validator(
        ["owner_id", "document_id", "analysis_run_id", "agent", "family", "category", "severity", "kind", "anchors",
         "explanation", "epistemic", "confidence", "verification", "fingerprint", "status"],
        {"severity": ["info", "warning", "critical"],
         "kind": ["replace", "delete", "insert", "question", "resolve_choice", "comment"],
         "status": ["pending", "accepted", "rejected", "stale", "superseded"],
         "confidence": ["low", "medium", "high"]}),
    "conversations": _validator(["owner_id", "document_id", "title"]),
    "messages": _validator(["owner_id", "conversation_id", "role", "content"],
                           {"role": ["user", "assistant", "notice"]}),
    "agent_runs": _validator(["owner_id", "analysis_run_id", "agent", "status", "expires_at"]),
    "exports": _validator(["owner_id", "document_id", "format"], {"format": ["md", "txt", "json", "docx"]}),
    "feedback": _validator(["owner_id", "document_id", "analysis_run_id", "rating"], {"rating": ["up", "down"]}),
}


def init_database(db, validators: bool = True):
    existing = set(db.list_collection_names())
    for name, validator in VALIDATORS.items():
        if name not in existing:
            db.create_collection(name)
        if validators:
            db.command("collMod", name, validator=validator, validationLevel="strict", validationAction="error")

    db.users.create_index("email", unique=True)
    db.projects.create_index([("owner_id", ASCENDING), ("is_default", ASCENDING)])
    # Index partiel : les projets sans clé ne doivent pas entrer en collision.
    db.projects.create_index("api_keys.prefix", unique=True,
                             partialFilterExpression={"api_keys.prefix": {"$exists": True}})
    db.documents.create_index([("owner_id", ASCENDING), ("project_id", ASCENDING), ("updated_at", DESCENDING)])
    db.documents.create_index([("project_id", ASCENDING), ("external_ref", ASCENDING)], unique=True,
                              partialFilterExpression={"external_ref": {"$exists": True}})
    db.document_versions.create_index([("document_id", ASCENDING), ("number", DESCENDING)], unique=True)
    db.analysis_runs.create_index([("document_id", ASCENDING), ("created_at", DESCENDING)])
    db.analysis_runs.create_index([("document_id", ASCENDING)], unique=True, name="one_active_run",
                                  partialFilterExpression={"active": True})
    db.analysis_runs.create_index([("status", ASCENDING), ("heartbeat_at", ASCENDING)])
    db.suggestions.create_index([("document_id", ASCENDING), ("status", ASCENDING), ("severity", DESCENDING)])
    db.suggestions.create_index("analysis_run_id")
    db.suggestions.create_index([("document_id", ASCENDING), ("fingerprint", ASCENDING), ("status", ASCENDING)])
    db.suggestions.create_index("owner_id")
    db.conversations.create_index([("document_id", ASCENDING), ("updated_at", DESCENDING)])
    db.messages.create_index([("conversation_id", ASCENDING), ("created_at", ASCENDING)])
    db.agent_runs.create_index("analysis_run_id")
    db.agent_runs.create_index("expires_at", expireAfterSeconds=0)
    db.exports.create_index([("document_id", ASCENDING), ("created_at", DESCENDING)])
    db.feedback.create_index([("analysis_run_id", ASCENDING), ("owner_id", ASCENDING)], unique=True)
    db.feedback.create_index([("owner_id", ASCENDING), ("document_id", ASCENDING)])
    db.feedback.create_index([("rating", ASCENDING), ("updated_at", DESCENDING)])
