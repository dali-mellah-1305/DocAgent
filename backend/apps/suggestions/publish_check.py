"""Vérification avant publication (README §20.8, RM-14)."""

import re

from ai.context import block_text
from apps.analysis import service as analysis
from apps.documents import service as documents
from core.mongo import get_db

THRESHOLD = 75
_MARKER = re.compile(r"\[(?:À COMPLÉTER|À ARBITRER)[^\]]*\]")


def check(doc: dict) -> dict:
    contradictions = [str(s["_id"]) for s in get_db().suggestions.find(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "status": "pending", "family": "coherence",
         "severity": "critical"}, {"_id": 1})]
    placeholders = [b["id"] for b in documents.blocks_of(doc) if _MARKER.search(block_text(b))]
    health = analysis.health_for(doc)
    blockers, warnings = [], []
    if contradictions:
        blockers.append({"code": "UNRESOLVED_CONTRADICTION", "count": len(contradictions),
                         "suggestion_ids": contradictions})
    if placeholders:
        blockers.append({"code": "PLACEHOLDER_REMAINING", "count": len(placeholders), "block_ids": placeholders})
    if not health["analyzed"]:
        warnings.append({"code": "NOT_ANALYZED"})
    else:
        if health["global"] < THRESHOLD:
            warnings.append({"code": "HEALTH_BELOW_THRESHOLD", "value": health["global"], "threshold": THRESHOLD})
        if health["basis"]["analysis_outdated"]:
            warnings.append({"code": "ANALYSIS_OUTDATED"})
    return {"ready": not blockers, "blockers": blockers, "warnings": warnings}
