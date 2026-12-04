import hashlib
import re
from typing import Literal

from pydantic import Field
from rest_framework.response import Response

from ai.templates_loader import load_templates
from apps.analysis import service as analysis
from apps.documents import importers, segmentation
from apps.documents import service as documents
from apps.documents.blocks import validate_blocks
from config.env import get_env
from core import errors
from core.api import API
from core.mongo import get_db, oid
from core.pagination import page_params, paginated
from core.validation import Body, parse_body


class NewDocument(Body):
    title: str = Field(default="", max_length=200)
    content: str = Field(min_length=1, max_length=1_000_000)
    format: Literal["auto", "text", "markdown"] = "auto"
    template_id: str | None = None
    project_id: str | None = None


class Patch(Body):
    revision: int = Field(ge=1)
    blocks: list | None = None
    title: str | None = Field(default=None, max_length=200)
    template_id: str | None = None
    force: bool = False


class NewVersion(Body):
    label: str | None = Field(default=None, max_length=120)


def check_template(template_id: str | None):
    if template_id and template_id not in load_templates():
        raise errors.ValidationFailed("Modèle documentaire inconnu.")


def public_document(doc: dict, *, with_blocks: bool = True) -> dict:
    data = {k: doc.get(k) for k in ("_id", "project_id", "title", "language", "template_id", "revision", "stats",
                                    "health", "last_analysis_run_id", "source", "external_ref", "flags",
                                    "created_at", "updated_at")}
    if with_blocks:
        data["blocks"] = documents.blocks_of(doc)
    return data


def public_version(version: dict, *, with_blocks: bool = False) -> dict:
    data = {k: version.get(k) for k in ("_id", "number", "kind", "reason", "label", "stats", "created_by",
                                        "created_at", "revision_at_snapshot")}
    if "proposal" in version:
        data["proposal_status"] = version["proposal"]["status"]
        if with_blocks:
            data["proposal"] = version["proposal"]
    if with_blocks:
        data["blocks"] = version["blocks"]
    return data


class DocumentsView(API):
    def get(self, request):
        page, size = page_params(request)
        sort = request.query_params.get("sort", "-updated_at")
        orders = {"updated_at": ("updated_at", 1), "-updated_at": ("updated_at", -1), "title": ("title", 1)}
        if sort not in orders:
            raise errors.ValidationFailed("Tri non autorisé.")
        query: dict = {"owner_id": self.owner_id}
        if project_id := request.query_params.get("project_id"):
            query["project_id"] = oid(project_id)
        if search := request.query_params.get("q"):
            query["title"] = {"$regex": re.escape(search[:100]), "$options": "i"}
        cursor = (get_db().documents.find(query, {"content": 0}).sort([orders[sort]])
                  .skip((page - 1) * size).limit(size))
        items = [public_document(d, with_blocks=False) for d in cursor]
        return self.ok(paginated(items, page, size, get_db().documents.count_documents(query)))

    def post(self, request):
        body = parse_body(NewDocument, request.data)
        check_template(body.template_id)
        blocks = segmentation.from_content(body.content, body.format)
        doc, version = documents.create_document(self.owner_id, blocks, title=body.title, template_id=body.template_id,
                                                 project_id=body.project_id)
        return self.ok({**public_document(doc), "version_id": version["_id"]}, 201)


class ImportView(API):
    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise errors.ValidationFailed("Le champ « file » est requis.")
        template_id = request.data.get("template_id") or None
        check_template(template_id)
        if upload.size > get_env().max_upload_mb * 1024 * 1024:
            raise errors.FileTooLarge()
        data = upload.read()
        filename = upload.name[-200:]
        fmt, blocks, warnings, pages = importers.import_file(filename, data)
        title = str(request.data.get("title") or "")[:200] or filename.rsplit(".", 1)[0]
        source = {"kind": "upload", "filename": filename, "format": fmt, "size_bytes": len(data),
                  "sha256": hashlib.sha256(data).hexdigest(), "import_report": {"warnings": warnings}}
        doc, version = documents.create_document(
            self.owner_id, blocks, title=title, template_id=template_id,
            project_id=request.data.get("project_id") or None, source=source)
        report = {"format": fmt, "pages": pages, "warnings": warnings, "detected_language": doc["language"]}
        return self.ok({**public_document(doc), "version_id": version["_id"], "import_report": report}, 201)


class DocumentView(API):
    def get(self, request, document_id):
        return self.ok(public_document(documents.get_document(self.owner_id, document_id)))

    def patch(self, request, document_id):
        body = parse_body(Patch, request.data)
        check_template(body.template_id)
        blocks = None
        if body.blocks is not None:
            try:
                blocks = validate_blocks(body.blocks)
            except ValueError as exc:
                raise errors.ValidationFailed(f"Blocs invalides : {str(exc)[:300]}") from exc
        doc = documents.update_document(self.owner_id, document_id, revision=body.revision, blocks=blocks,
                                        title=body.title, template_id=body.template_id, force=body.force)
        return self.ok({"revision": doc["revision"], "updated_at": doc["updated_at"], "stats": doc["stats"],
                        "title": doc["title"], "template_id": doc.get("template_id")})

    def delete(self, request, document_id):
        documents.delete_document(self.owner_id, document_id)
        return Response(status=204)


class VersionsView(API):
    def get(self, request, document_id):
        doc = documents.get_document(self.owner_id, document_id)
        page, size = page_params(request, default_size=50)
        query = {"document_id": doc["_id"], "owner_id": self.owner_id}
        cursor = (get_db().document_versions.find(query, {"blocks": 0}).sort("number", -1)
                  .skip((page - 1) * size).limit(size))
        return self.ok(paginated([public_version(v) for v in cursor], page, size,
                                 get_db().document_versions.count_documents(query)))

    def post(self, request, document_id):
        body = parse_body(NewVersion, request.data)
        doc = documents.get_document(self.owner_id, document_id)
        return self.ok(public_version(documents.snapshot(doc, "manual", label=body.label)), 201)


class VersionView(API):
    def get(self, request, document_id, version_id):
        documents.get_document(self.owner_id, document_id)
        return self.ok(public_version(documents.get_version(self.owner_id, document_id, version_id), with_blocks=True))


class RestoreView(API):
    def post(self, request, document_id, version_id):
        doc, backup, superseded = documents.restore_version(self.owner_id, document_id, version_id)
        analysis.refresh_health(doc)
        return self.ok({"document": public_document(doc), "backup_version_id": backup["_id"],
                        "superseded_suggestions": superseded})


class DiscardView(API):
    def post(self, request, document_id, version_id):
        version = documents.get_version(self.owner_id, document_id, version_id)
        if version["kind"] != "proposal" or version["proposal"]["status"] != "pending":
            raise errors.ProposalNotPending()
        get_db().document_versions.update_one({"_id": version["_id"]}, {"$set": {"proposal.status": "discarded"}})
        return self.ok({"status": "discarded"})


class HealthScoreView(API):
    def get(self, request, document_id):
        return self.ok(analysis.health_for(documents.get_document(self.owner_id, document_id)))
