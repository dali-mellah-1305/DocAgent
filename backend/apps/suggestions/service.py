"""Lecture, décisions et traitement en lot des suggestions."""

from pymongo.errors import PyMongoError

from apps.analysis import service as analysis
from apps.documents import service as documents
from apps.suggestions import apply
from core import errors
from core.mongo import get_db, now, oid, serialize

RETRIES = 3
HIDDEN = ("owner_id", "fingerprint", "schema_version")


def public(suggestion: dict) -> dict:
    return serialize({k: v for k, v in suggestion.items() if k not in HIDDEN})


def get_suggestion(owner_id, suggestion_id) -> dict:
    found = get_db().suggestions.find_one({"_id": oid(suggestion_id), "owner_id": owner_id})
    if not found:
        raise errors.NotFound("Suggestion introuvable.")
    return found


def refresh_anchors(doc: dict, items: list[dict]) -> list[dict]:
    """Réancrage paresseux : positions à jour, ou statut stale si l'extrait a disparu."""
    by_id = {b["id"]: b for b in documents.blocks_of(doc)}
    for item in items:
        if item["status"] != "pending":
            continue
        valid, anchors = apply.reanchor(item, by_id)
        if not valid:
            item["status"] = "stale"
            get_db().suggestions.update_one({"_id": item["_id"]}, {"$set": {"status": "stale", "updated_at": now()}})
        elif anchors != item["anchors"]:
            item["anchors"] = anchors
            get_db().suggestions.update_one({"_id": item["_id"]}, {"$set": {"anchors": anchors}})
    return items


def list_suggestions(doc: dict, filters: dict, page: int, size: int) -> tuple[list[dict], int]:
    base = {"document_id": doc["_id"], "owner_id": doc["owner_id"]}
    pending = list(get_db().suggestions.find({**base, "status": "pending"}))
    refresh_anchors(doc, pending)
    query = {**base, **filters}
    total = get_db().suggestions.count_documents(query)
    cursor = (get_db().suggestions.find(query).sort([("created_at", -1), ("position", 1)])
              .skip((page - 1) * size).limit(size))
    return list(cursor), total


def _commit(owner_id, document_id, mutate):
    """Applique `mutate(draft)` avec contrôle de révision ; 3 essais."""
    for _ in range(RETRIES):
        doc = documents.get_document(owner_id, document_id)
        draft = apply.Draft(documents.blocks_of(doc))
        outcome = mutate(doc, draft)
        if not (draft.changed or draft.inserted or draft.deleted):
            return doc, draft, outcome
        documents.check_length(draft.blocks)
        updated = documents.write_blocks(owner_id, doc["_id"], doc["revision"], draft.blocks)
        if updated:
            return updated, draft, outcome
    raise errors.RevisionConflict()


def _decide(suggestion_id, status: str, decision: dict):
    get_db().suggestions.update_one(
        {"_id": suggestion_id}, {"$set": {"status": status, "decision": decision, "updated_at": now()}})


def _affected(doc: dict, draft: apply.Draft) -> list[dict]:
    touched = draft.changed | draft.deleted
    if not touched:
        return []
    items = list(get_db().suggestions.find(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "status": "pending",
         "anchors.block_id": {"$in": list(touched)}}))
    refresh_anchors(doc, items)
    return [{"id": str(s["_id"]), "status": s["status"], "anchors": s["anchors"]} for s in items]


def _supersede_group(suggestion: dict):
    """RC-2 : accepter une alternative écarte les autres."""
    if not suggestion.get("conflict_group") or suggestion["kind"] not in ("replace", "delete"):
        return
    get_db().suggestions.update_many(
        {"analysis_run_id": suggestion["analysis_run_id"], "owner_id": suggestion["owner_id"],
         "conflict_group": suggestion["conflict_group"], "status": "pending", "_id": {"$ne": suggestion["_id"]}},
        {"$set": {"status": "superseded", "updated_at": now()}})


def _response(doc, draft, suggestion_id, status, before: dict | None, extra: dict | None = None) -> dict:
    health = analysis.refresh_health(doc)
    delta = None
    if health["global"] is not None and before and before.get("global") is not None:
        delta = health["global"] - before["global"]
    return {
        "suggestion": {"id": str(suggestion_id), "status": status},
        "document": {"revision": doc["revision"], **(draft.summary() if draft else
                     {"changed_blocks": [], "inserted_blocks": [], "deleted_block_ids": []})},
        "affected_suggestions": _affected(doc, draft) if draft else [],
        "health_score": {"global": health["global"], "delta": delta},
        **(extra or {}),
    }


def _mark_stale(suggestion):
    get_db().suggestions.update_one({"_id": suggestion["_id"]}, {"$set": {"status": "stale", "updated_at": now()}})


def accept(owner_id, suggestion_id, *, option_id=None, custom_value=None, alternative_index=None, user_id=None) -> dict:
    suggestion = get_suggestion(owner_id, suggestion_id)
    if suggestion["status"] != "pending":
        raise errors.SuggestionNotPending()
    if suggestion["kind"] in ("question", "comment"):
        raise errors.ValidationFailed("Cette suggestion ne s'accepte pas directement : répondez à la question ou ignorez-la.")
    if suggestion["kind"] == "resolve_choice" and not (option_id or (custom_value or "").strip()):
        raise errors.ValidationFailed("Choisissez une option ou saisissez une valeur.")
    before = documents.get_document(owner_id, suggestion["document_id"]).get("health")
    backup = None

    def mutate(doc, draft):
        nonlocal backup
        try:
            apply.apply_suggestion(draft, suggestion, option_id=option_id,
                                   custom_value=(custom_value or "").strip() or None,
                                   alternative_index=alternative_index)
        except apply.Stale:
            _mark_stale(suggestion)
            raise errors.SuggestionStale(suggestion_id=str(suggestion["_id"])) from None
        except ValueError as exc:
            raise errors.ValidationFailed(str(exc)) from exc
        if suggestion["kind"] == "resolve_choice" and (
            backup is None or backup["revision_at_snapshot"] != doc["revision"]
        ):
            backup = documents.snapshot(doc, "before_choice_apply", created_by="system")

    doc, draft, _ = _commit(owner_id, suggestion["document_id"], mutate)
    _decide(suggestion["_id"], "accepted", {
        "at": now(), "by": user_id, "option_id": option_id, "custom_value": custom_value,
        "alternative_index": alternative_index, "applied_revision": doc["revision"]})
    _supersede_group(suggestion)
    return _response(doc, draft, suggestion["_id"], "accepted", before,
                     {"backup_version_id": str(backup["_id"]) if backup else None})


def reject(owner_id, suggestion_id, *, reason=None, user_id=None) -> dict:
    suggestion = get_suggestion(owner_id, suggestion_id)
    if suggestion["status"] != "pending":
        raise errors.SuggestionNotPending()
    doc = documents.get_document(owner_id, suggestion["document_id"])
    before = doc.get("health")
    _decide(suggestion["_id"], "rejected", {"at": now(), "by": user_id, "reason": reason})
    return _response(doc, None, suggestion["_id"], "rejected", before)


def answer(owner_id, suggestion_id, *, answer_text: str, apply_now: bool, leave_placeholder: bool, user_id=None) -> dict:
    suggestion = get_suggestion(owner_id, suggestion_id)
    if suggestion["status"] != "pending":
        raise errors.SuggestionNotPending()
    if suggestion["kind"] != "question":
        raise errors.ValidationFailed("Cette suggestion n'attend pas de réponse.")
    value = " ".join(answer_text.split())
    if leave_placeholder:
        label = suggestion["question"]["text"].rstrip(" ?").replace("[", "(").replace("]", ")")
        value = f"[À COMPLÉTER : {label}]"
    if not value:
        raise errors.ValidationFailed("La réponse est vide.")
    doc = documents.get_document(owner_id, suggestion["document_id"])
    before = doc.get("health")

    def preview(_doc, draft):
        try:
            apply.apply_suggestion(draft, suggestion, answer=value)
        except apply.Stale:
            _mark_stale(suggestion)
            raise errors.SuggestionStale(suggestion_id=str(suggestion["_id"])) from None

    insert = suggestion["question"]["insert"]
    text = insert["template"].replace("{{answer}}", value)
    child = {
        **{k: suggestion[k] for k in ("document_id", "owner_id", "analysis_run_id", "anchors", "family", "category",
                                      "severity", "confidence")},
        "agent": "user_answer", "kind": "insert" if insert["position"] == "after" else "replace", "title": None,
        "original": insert.get("quote"), "replacement": text, "alternatives": [], "options": [],
        "allow_custom": False, "question": None, "explanation": "Texte construit à partir de votre réponse.",
        "epistemic": "missing" if leave_placeholder else "user_provided",
        "verification": {"status": "passed", "checks": [{"name": "deterministic_template", "passed": True}]},
        "conflict_group": None, "group_key": None, "fingerprint": f"answer:{suggestion['_id']}",
        "parent_suggestion_id": suggestion["_id"], "status": "accepted" if apply_now else "pending",
        "decision": None, "position": suggestion.get("position", 0), "created_at": now(), "updated_at": now(),
        "schema_version": 1,
    }
    if not apply_now:
        if child["kind"] == "insert":
            raise errors.ValidationFailed("Une insertion doit être appliquée directement (apply: true).")
        draft = apply.Draft(documents.blocks_of(doc))
        preview(doc, draft)
        child["_id"] = get_db().suggestions.insert_one(child).inserted_id
        _decide(suggestion["_id"], "superseded", {"at": now(), "by": user_id, "answer": value})
        return _response(doc, None, suggestion["_id"], "superseded", before, {"created_suggestion": public(child)})

    doc, draft, _ = _commit(owner_id, suggestion["document_id"], preview)
    child["decision"] = {"at": now(), "by": user_id, "applied_revision": doc["revision"]}
    child["_id"] = get_db().suggestions.insert_one(child).inserted_id
    _decide(suggestion["_id"], "accepted", {
        "at": now(), "by": user_id, "answer": None if leave_placeholder else value,
        "applied_revision": doc["revision"]})
    return _response(doc, draft, suggestion["_id"], "accepted", before, {"created_suggestion": public(child)})


def batch(owner_id, document_id, *, action: str, ids: list[str] | None, filters: dict | None, user_id=None) -> dict:
    doc = documents.get_document(owner_id, document_id)
    before = doc.get("health")
    query = {"document_id": doc["_id"], "owner_id": owner_id, "status": "pending"}
    if ids is not None:
        query["_id"] = {"$in": [oid(i) for i in ids]}
    for key, values in (filters or {}).items():
        query[key] = {"$in": values}
    items = list(get_db().suggestions.find(query).limit(201))
    if len(items) > 200:
        raise errors.ValidationFailed("200 suggestions au maximum par lot.")

    if action == "reject":
        for item in items:
            _decide(item["_id"], "rejected", {"at": now(), "by": user_id})
        health = analysis.refresh_health(doc)
        return {"backup_version_id": None, "results": [{"id": str(i["_id"]), "outcome": "rejected"} for i in items],
                "document": {"revision": doc["revision"], "changed_blocks": [], "inserted_blocks": [],
                             "deleted_block_ids": []},
                "health_score": {"global": health["global"], "delta": None}}

    eligible = [i for i in items if i["kind"] in ("replace", "delete")]
    # Position décroissante : les positions restantes restent valides.
    eligible.sort(key=lambda s: (s["anchors"][0]["block_id"], -s["anchors"][0]["start"]))
    backup = None

    def mutate(current, draft):
        nonlocal backup
        outcomes: dict = {}
        groups: set = set()
        for item in eligible:
            group = (item["analysis_run_id"], item.get("conflict_group")) if item.get("conflict_group") else None
            if group and group in groups:
                outcomes[item["_id"]] = "skipped"
                continue
            try:
                apply.apply_suggestion(draft, item)
                outcomes[item["_id"]] = "applied"
                if group:
                    groups.add(group)
            except apply.Stale:
                outcomes[item["_id"]] = "stale"
        if "applied" in outcomes.values() and (
            backup is None or backup["revision_at_snapshot"] != current["revision"]
        ):
            backup = documents.snapshot(current, "before_batch_apply", created_by="system")
        return outcomes

    doc, draft, outcomes = _commit(owner_id, document_id, mutate)
    for item in eligible:
        outcome = outcomes[item["_id"]]
        try:
            if outcome == "applied":
                _decide(item["_id"], "accepted", {"at": now(), "by": user_id, "applied_revision": doc["revision"]})
                _supersede_group(item)
            elif outcome == "stale":
                _mark_stale(item)
        except PyMongoError:
            # Le texte est écrit ; le statut sera corrigé au prochain réancrage.
            continue
    _affected(doc, draft)
    health = analysis.refresh_health(doc)
    delta = None
    if health["global"] is not None and before and before.get("global") is not None:
        delta = health["global"] - before["global"]
    results = [{"id": str(i["_id"]), "outcome": outcomes.get(i["_id"], "skipped")} for i in items]
    return {"backup_version_id": str(backup["_id"]) if backup else None, "results": results,
            "document": {"revision": doc["revision"], **draft.summary()},
            "health_score": {"global": health["global"], "delta": delta}}
