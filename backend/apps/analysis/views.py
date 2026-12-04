from typing import Literal

from pydantic import Field

from apps.analysis import runner
from apps.documents import service as documents
from apps.documents.views import check_template
from apps.workflows import feedback
from core import errors
from core.api import API, AIView
from core.mongo import get_db, oid
from core.pagination import page_params, paginated
from core.validation import Body, parse_body


class NewAnalysis(Body):
    agents: list[Literal["writing", "coherence", "completeness"]] = Field(
        default_factory=lambda: ["writing", "coherence", "completeness"])
    template_id: str | None = None


def public_run(run: dict) -> dict:
    data = {k: run.get(k) for k in ("_id", "document_id", "kind", "status", "steps", "result", "warnings", "error",
                                    "usage", "providers", "created_at", "completed_at")}
    if run["kind"] == "agent_workflow":
        workflow = run.get("workflow") or {}
        data["workflow"] = {key: workflow.get(key) for key in
                            ("plan", "interrupt", "detail_level", "policy_adjustments", "cancel_requested")}
    return data


class AnalysesView(AIView):
    def post(self, request, document_id):
        body = parse_body(NewAnalysis, request.data)
        check_template(body.template_id)
        doc = documents.get_document(self.owner_id, document_id)
        run = runner.start_analysis(doc, agents=body.agents, template_id=body.template_id)
        return self.ok({"run_id": run["_id"], "status": "queued", "poll_url": f"/api/v1/analyses/{run['_id']}"}, 202)

    def get(self, request, document_id):
        doc = documents.get_document(self.owner_id, document_id)
        page, size = page_params(request)
        query = {"document_id": doc["_id"], "owner_id": self.owner_id}
        cursor = get_db().analysis_runs.find(query).sort("created_at", -1).skip((page - 1) * size).limit(size)
        return self.ok(paginated([public_run(r) for r in cursor], page, size,
                                 get_db().analysis_runs.count_documents(query)))


class RunView(API):
    def get(self, request, run_id):
        run = get_db().analysis_runs.find_one({"_id": oid(run_id), "owner_id": self.owner_id})
        if not run:
            raise errors.NotFound("Analyse introuvable.")
        data = public_run(run)
        if run["kind"] == "agent_workflow":
            data["feedback"] = feedback.of_run(self.owner_id, run["_id"])
        return self.ok(data)
