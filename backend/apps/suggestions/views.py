from typing import Literal

from pydantic import Field

from apps.documents import service as documents
from apps.suggestions import publish_check, service
from core import errors
from core.api import API
from core.mongo import oid
from core.pagination import page_params
from core.validation import Body, parse_body


class Accept(Body):
    option_id: str | None = None
    custom_value: str | None = Field(default=None, max_length=500)
    alternative_index: int | None = Field(default=None, ge=0, le=3)


class Reject(Body):
    reason: Literal["incorrect", "not_relevant", "style_preference", "other"] | None = None


class Answer(Body):
    answer: str = Field(default="", max_length=500)
    apply: bool = True
    leave_placeholder: bool = False


class BatchFilter(Body):
    family: list[Literal["corrections", "clarity", "coherence", "missing", "structure"]] | None = None
    run_id: str | None = None
    group_key: str | None = Field(default=None, max_length=200)


class Batch(Body):
    action: Literal["accept", "reject"]
    suggestion_ids: list[str] | None = Field(default=None, max_length=200)
    filter: BatchFilter | None = None


_FILTERS = {
    "status": {"pending", "accepted", "rejected", "stale", "superseded"},
    "family": {"corrections", "clarity", "coherence", "missing", "structure"},
    "severity": {"info", "warning", "critical"},
}


class SuggestionsView(API):
    def get(self, request, document_id):
        doc = documents.get_document(self.owner_id, document_id)
        page, size = page_params(request, default_size=100)
        filters: dict = {"status": "pending"}
        for key, allowed in _FILTERS.items():
            if value := request.query_params.get(key):
                if value not in allowed:
                    raise errors.ValidationFailed(f"Valeur de filtre inconnue : {key}.")
                filters[key] = value
        if run_id := request.query_params.get("run_id"):
            filters["analysis_run_id"] = oid(run_id)
        if block_id := request.query_params.get("block_id"):
            filters["anchors.block_id"] = str(block_id)
        items, total = service.list_suggestions(doc, filters, page, size)
        return self.ok({"items": [service.public(s) for s in items], "page": page, "page_size": size, "total": total,
                        "revision": doc["revision"]})


class AcceptView(API):
    def post(self, request, suggestion_id):
        body = parse_body(Accept, request.data)
        return self.ok(service.accept(self.owner_id, suggestion_id, option_id=body.option_id,
                                      custom_value=body.custom_value, alternative_index=body.alternative_index,
                                      user_id=self.owner_id))


class RejectView(API):
    def post(self, request, suggestion_id):
        body = parse_body(Reject, request.data)
        return self.ok(service.reject(self.owner_id, suggestion_id, reason=body.reason, user_id=self.owner_id))


class AnswerView(API):
    def post(self, request, suggestion_id):
        body = parse_body(Answer, request.data)
        return self.ok(service.answer(self.owner_id, suggestion_id, answer_text=body.answer, apply_now=body.apply,
                                      leave_placeholder=body.leave_placeholder, user_id=self.owner_id))


class BatchView(API):
    def post(self, request, document_id):
        body = parse_body(Batch, request.data)
        filters = {}
        if body.filter:
            if body.filter.family:
                filters["family"] = body.filter.family
            if body.filter.run_id:
                filters["analysis_run_id"] = [oid(body.filter.run_id)]
            if body.filter.group_key:
                filters["group_key"] = [body.filter.group_key]
        if body.suggestion_ids is None and not filters:
            raise errors.ValidationFailed("Indiquez suggestion_ids ou un filtre.")
        return self.ok(service.batch(self.owner_id, document_id, action=body.action, ids=body.suggestion_ids,
                                     filters=filters, user_id=self.owner_id))


class PublishCheckView(API):
    def get(self, request, document_id):
        return self.ok(publish_check.check(documents.get_document(self.owner_id, document_id)))
