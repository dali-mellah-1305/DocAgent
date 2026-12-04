from typing import Literal

from pydantic import Field, model_validator
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.documents.views import check_template
from apps.integrations import service
from core import errors
from core.auth import ApiKeyAuthentication, require_scope
from core.mongo import get_db, oid
from core.throttling import IntegrationRateThrottle
from core.validation import Body, parse_body


class SourceDocument(Body):
    title: str = Field(min_length=1, max_length=200)
    format: Literal["text", "markdown"]
    content: str = Field(min_length=1, max_length=1_000_000)
    language: Literal["fr", "en"] | None = None
    template_id: str | None = None


class Options(Body):
    pii_masking: Literal[False] = False
    extraction_schema: dict | None = None


class Process(Body):
    contract_version: Literal["1.0"]
    external_ref: str | None = Field(default=None, max_length=200)
    document: SourceDocument
    tasks: list[Literal["analyze", "summarize", "restructure", "extract"]] = Field(min_length=1)
    options: Options = Field(default_factory=Options)
    mode: Literal["async", "sync"] = "async"

    @model_validator(mode="after")
    def check_options(self):
        if self.options.extraction_schema is not None and "extract" not in self.tasks:
            raise ValueError("extraction_schema nécessite la tâche extract.")
        return self


class IntegrationView(APIView):
    authentication_classes = [ApiKeyAuthentication]
    throttle_classes = [IntegrationRateThrottle]


class ProcessView(IntegrationView):
    def post(self, request):
        context = require_scope(request, "process")
        body = parse_body(Process, request.data)
        check_template(body.document.template_id)
        job = service.start_job(context.owner_id, context.project_id, body)
        if not job:
            raise errors.NotFound("Traitement introuvable.")
        sync = body.mode == "sync" and job["input"]["word_count"] <= 2500
        if sync and job["status"] in ("completed", "partial", "failed"):
            return Response(service.job_response(job))
        data = service.job_response(job)
        return Response({**{k: data[k] for k in ("job_id", "status", "document_id", "workspace_url")},
                         "poll_url": f"/api/v1/integrations/jobs/{data['job_id']}"}, status=202)


class JobView(IntegrationView):
    def get(self, request, job_id):
        context = require_scope(request, "process")
        job = get_db().analysis_runs.find_one({"_id": oid(job_id), "owner_id": context.owner_id, "kind": "integration"})
        if not job or not get_db().documents.find_one({"_id": job["document_id"], "project_id": context.project_id}):
            raise errors.NotFound("Traitement introuvable.")
        return Response(service.job_response(job))
