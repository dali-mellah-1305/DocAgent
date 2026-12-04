"""Documents, versions et suppression en cascade (README §16.7 et §19.5).

Chaque fonction exige owner_id : aucune requête n'est faite sans filtre de propriétaire.
"""

from pymongo import DESCENDING, ReturnDocument

from ai.context import document_text
from ai.language import detect_language
from ai.verification import injection, pii
from apps.documents import blocks as block_model
from config.env import get_env
from core import errors
from core.mongo import get_db, now, oid

MAX_SNAPSHOTS = 50


def get_document(owner_id, document_id) -> dict:
    doc = get_db().documents.find_one({"_id": oid(document_id), "owner_id": owner_id})
    if not doc:
        raise errors.NotFound("Document introuvable.")
    return doc


def blocks_of(doc: dict) -> list[dict]:
    return doc["content"]["blocks"]


def check_length(blocks: list[dict]):
    limit = get_env().max_document_words
    if block_model.stats(blocks)["words"] > limit:
        raise errors.DocumentTooLong(f"Le document dépasse {limit} mots.", max_words=limit)


def flags_for(blocks: list[dict]) -> dict:
    return {"injection_suspected": bool(injection.suspicious_blocks(blocks)),
            "pii_detected": bool(pii.detect(document_text(blocks)))}


def default_project_id(owner_id):
    project = get_db().projects.find_one({"owner_id": owner_id, "is_default": True}, {"_id": 1})
    if not project:
        raise errors.NotFound("Projet par défaut introuvable.")
    return project["_id"]


def resolve_project_id(owner_id, project_id):
    if not project_id:
        return default_project_id(owner_id)
    project = get_db().projects.find_one({"_id": oid(project_id), "owner_id": owner_id}, {"_id": 1})
    if not project:
        raise errors.NotFound("Projet introuvable.")
    return project["_id"]


def create_document(owner_id, blocks: list[dict], *, title: str = "", project_id=None, template_id=None,
                    source: dict | None = None, external_ref: str | None = None,
                    language: str | None = None) -> tuple[dict, dict]:
    if not any(b.get("text", "").strip() or b.get("rows") for b in blocks):
        raise errors.EmptyDocument()
    check_length(blocks)
    timestamp = now()
    doc = {
        "owner_id": owner_id,
        "project_id": resolve_project_id(owner_id, project_id),
        "title": (title.strip() or block_model.title_from(blocks))[:200],
        "language": language or detect_language(document_text(blocks)),
        "template_id": template_id,
        "content": {"blocks": blocks},
        "revision": 1,
        "stats": block_model.stats(blocks),
        "source": source or {"kind": "text", "import_report": {"warnings": []}},
        "health": None,
        "last_analysis_run_id": None,
        "last_snapshot_revision": None,
        "flags": flags_for(blocks),
        "created_at": timestamp,
        "updated_at": timestamp,
        "schema_version": 1,
    }
    if external_ref:
        doc["external_ref"] = external_ref
    doc["_id"] = get_db().documents.insert_one(doc).inserted_id
    version = snapshot(doc, "import", created_by="system")
    return doc, version


def write_blocks(owner_id, document_id, expected_revision: int, blocks: list[dict], extra: dict | None = None) -> dict | None:
    """Écriture avec concurrence optimiste ; None si la révision a changé."""
    update = {"content.blocks": blocks, "stats": block_model.stats(blocks), "flags": flags_for(blocks),
              "updated_at": now(), **(extra or {})}
    return get_db().documents.find_one_and_update(
        {"_id": document_id, "owner_id": owner_id, "revision": expected_revision},
        {"$set": update, "$inc": {"revision": 1}},
        return_document=ReturnDocument.AFTER,
    )


def update_document(owner_id, document_id, *, revision: int, blocks=None, title=None, template_id=None,
                    language: str | None = None, force: bool = False) -> dict:
    doc = get_document(owner_id, document_id)
    if doc["revision"] != revision:
        if not force:
            raise errors.RevisionConflict(server_revision=doc["revision"])
        snapshot(doc, "before_force_save", created_by="system")
    extra = {}
    if title is not None:
        extra["title"] = title.strip()[:200] or doc["title"]
    if template_id is not None:
        extra["template_id"] = template_id or None
    if language is not None:
        extra["language"] = language
    if blocks is None:
        blocks = blocks_of(doc)
    else:
        check_length(blocks)
    updated = write_blocks(owner_id, doc["_id"], doc["revision"], blocks, extra)
    if not updated:
        current = get_document(owner_id, document_id)
        raise errors.RevisionConflict(server_revision=current["revision"])
    return updated


# --- Versions -------------------------------------------------------------------
def next_version_number(document_id) -> int:
    last = get_db().document_versions.find_one({"document_id": document_id}, {"number": 1},
                                               sort=[("number", DESCENDING)])
    return (last["number"] + 1) if last else 1


def insert_version(doc: dict, *, kind: str, reason: str, blocks: list[dict], created_by: str, label=None,
                   proposal: dict | None = None) -> dict:
    from pymongo.errors import DuplicateKeyError

    version = {
        "document_id": doc["_id"], "owner_id": doc["owner_id"], "kind": kind, "reason": reason, "label": label,
        "blocks": blocks, "revision_at_snapshot": doc["revision"], "stats": block_model.stats(blocks),
        "created_by": created_by, "created_at": now(), "schema_version": 1,
    }
    if proposal is not None:
        version["proposal"] = proposal
    for _ in range(5):
        version["number"] = next_version_number(doc["_id"])
        version.pop("_id", None)
        try:
            version["_id"] = get_db().document_versions.insert_one(version).inserted_id
            return version
        except DuplicateKeyError:  # deux snapshots simultanés : numéro suivant
            continue
    raise errors.RevisionConflict()


def snapshot(doc: dict, reason: str, *, created_by: str = "user", label: str | None = None) -> dict:
    version = insert_version(doc, kind="snapshot", reason=reason, blocks=blocks_of(doc), created_by=created_by,
                             label=label)
    get_db().documents.update_one({"_id": doc["_id"]}, {"$set": {"last_snapshot_revision": doc["revision"]}})
    # Élagage : les 50 derniers snapshots plus la version d'import
    old = get_db().document_versions.find(
        {"document_id": doc["_id"], "kind": "snapshot", "reason": {"$ne": "import"}}, {"_id": 1}
    ).sort("number", DESCENDING).skip(MAX_SNAPSHOTS)
    stale = [v["_id"] for v in old]
    if stale:
        get_db().document_versions.delete_many({"_id": {"$in": stale}})
    return version


def get_version(owner_id, document_id, version_id) -> dict:
    version = get_db().document_versions.find_one(
        {"_id": oid(version_id), "document_id": oid(document_id), "owner_id": owner_id})
    if not version:
        raise errors.NotFound("Version introuvable.")
    return version


def restore_version(owner_id, document_id, version_id) -> tuple[dict, dict, int]:
    """Restaure un snapshot ou applique une proposition ; rien n'est écrasé sans copie."""
    doc = get_document(owner_id, document_id)
    version = get_version(owner_id, document_id, version_id)
    is_proposal = version["kind"] == "proposal"
    if is_proposal and version["proposal"]["status"] != "pending":
        raise errors.ProposalNotPending()
    if is_proposal and version["revision_at_snapshot"] != doc["revision"]:
        raise errors.RevisionConflict("Le document a changé depuis cette proposition. Préparez une nouvelle proposition.",
                                      server_revision=doc["revision"])
    backup = snapshot(doc, "before_proposal_apply" if is_proposal else "before_restore", created_by="system")
    extra = {}
    if is_proposal:
        extra["template_id"] = version["proposal"]["template_id"]
    updated = write_blocks(owner_id, doc["_id"], doc["revision"], version["blocks"], extra)
    if not updated:
        raise errors.RevisionConflict()
    superseded = 0
    if is_proposal:
        get_db().document_versions.update_one({"_id": version["_id"]}, {"$set": {"proposal.status": "applied"}})
        superseded = get_db().suggestions.update_many(
            {"document_id": doc["_id"], "owner_id": owner_id, "status": "pending"},
            {"$set": {"status": "superseded", "updated_at": now()}}).modified_count
    return updated, backup, superseded


def delete_document(owner_id, document_id):
    doc = get_document(owner_id, document_id)
    db = get_db()
    # Enfants d'abord : une interruption ne laisse pas d'orphelins visibles.
    for name in ("feedback", "messages", "conversations", "suggestions", "agent_runs", "analysis_runs", "exports",
                 "document_versions"):
        db[name].delete_many({"document_id": doc["_id"], "owner_id": owner_id})
    db.documents.delete_one({"_id": doc["_id"], "owner_id": owner_id})
