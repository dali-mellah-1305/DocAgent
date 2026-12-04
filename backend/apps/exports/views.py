import hashlib
import re
import unicodedata
from typing import Literal

from django.http import HttpResponse
from pydantic import Field

from apps.analysis import service as analysis
from apps.documents import exporters
from apps.documents import service as documents
from apps.generation import service as generation
from core.api import API
from core.mongo import get_db, now, serialize
from core.validation import Body, parse_body


class Include(Body):
    summary: bool = False
    change_log: bool = False
    metadata: bool = False


class Export(Body):
    format: Literal["md", "txt", "json", "docx"]
    version_id: str | None = None
    include: Include = Field(default_factory=Include)


TYPES = {
    "md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8", "json": "application/json",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def slug(title: str) -> str:
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")[:60] or "document"


def change_log(doc: dict) -> list[dict]:
    items = get_db().suggestions.find(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "status": "accepted"}).sort("updated_at", 1)
    return serialize([{"original": s.get("original"), "replacement": s.get("replacement"), "category": s["category"],
                       "agent": s["agent"], "analysis_run_id": s["analysis_run_id"], "decision": s.get("decision")}
                      for s in items])


class ExportsView(API):
    def post(self, request, document_id):
        body = parse_body(Export, request.data)
        doc = documents.get_document(self.owner_id, document_id)
        blocks = documents.blocks_of(doc)
        version = None
        if body.version_id:
            version = documents.get_version(self.owner_id, document_id, body.version_id)
            blocks = version["blocks"]
        summary = generation.latest_summary(doc) if body.include.summary else None
        if body.format in ("md", "txt"):
            text = exporters.to_markdown(blocks) if body.format == "md" else exporters.to_text(blocks)
            if summary:
                text += "\n" + exporters.summary_markdown(summary)
            data = text.encode()
        elif body.format == "json":
            health = analysis.health_for(doc) if body.include.metadata else None
            data = exporters.to_json(doc, blocks, serialize(now()), summary=summary,
                                     change_log=change_log(doc) if body.include.change_log else None,
                                     health=health).encode()
        else:
            data = exporters.to_docx(blocks, doc["title"], summary)
        filename = f"{slug(doc['title'])}.{body.format}"
        get_db().exports.insert_one({
            "owner_id": self.owner_id, "document_id": doc["_id"], "version_id": version["_id"] if version else None,
            "revision": doc["revision"], "format": body.format,
            "options": {f"include_{k}": v for k, v in body.include.model_dump().items()},
            "filename": filename, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
            "created_at": now(), "schema_version": 1})
        response = HttpResponse(data, content_type=TYPES[body.format])
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        return response
