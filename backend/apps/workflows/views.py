from typing import Literal

from pydantic import Field

from ai.intent import RequestMode
from ai.retrieval import MAX_REFERENCES
from apps.documents import service as documents
from apps.generation.views import Selection, resolve_selection
from apps.workflows import feedback, runtime
from config.env import get_env
from core import errors
from core.api import API, AIView
from core.mongo import oid
from core.validation import Body, parse_body


class WorkflowOptions(Body):
    plan_only: bool = False


class WorkflowRequest(Body):
    prompt: str = Field(default="", max_length=4000)
    mode: RequestMode | None = None
    selection: Selection | None = None
    conversation_id: str | None = None
    source_ids: list[str] = Field(default_factory=list, max_length=MAX_REFERENCES)
    options: WorkflowOptions = Field(default_factory=WorkflowOptions)


class Clarification(Body):
    answer: str = Field(min_length=1, max_length=1000)


class Cancel(Body):
    keep_outputs: bool = False


class Feedback(Body):
    rating: Literal["up", "down"]
    comment: str | None = Field(default=None, max_length=1000)


class WorkflowsView(AIView):
    def post(self, request, document_id):
        if not get_env().agentic_enabled:
            raise errors.NotFound("Le traitement agentique est désactivé.")
        body = parse_body(WorkflowRequest, request.data)
        prompt = body.prompt.strip()
        if not prompt and not body.mode:
            raise errors.ValidationFailed("Indiquez une demande ou choisissez une action.")
        if body.source_ids and body.selection:
            raise errors.ValidationFailed("Les documents de référence s’utilisent avec le contexte Document entier.")
        doc = documents.get_document(self.owner_id, document_id)
        selection = resolve_selection(doc, body.selection) if body.selection else None
        conversation_id = oid(body.conversation_id) if body.conversation_id else None
        return self.ok(runtime.start(doc, prompt, body.mode, selection, conversation_id,
                                     plan_only=body.options.plan_only, source_ids=[oid(value) for value in body.source_ids]), 202)


class ResumeView(AIView):
    def post(self, request, run_id):
        body = parse_body(Clarification, request.data)
        if not body.answer.strip():
            raise errors.ValidationFailed("Saisissez une précision.")
        return self.ok(runtime.resume(runtime.owned_run(self.owner_id, oid(run_id)), body.answer.strip()), 202)


class CancelView(AIView):
    def post(self, request, run_id):
        body = parse_body(Cancel, request.data)
        if body.keep_outputs:
            raise errors.ValidationFailed("La conservation des résultats intermédiaires est indisponible.")
        return self.ok(runtime.cancel(runtime.owned_run(self.owner_id, oid(run_id))), 202)


class FeedbackView(API):
    """Jugement de l'utilisateur sur une réponse : sans appel au modèle."""

    def post(self, request, run_id):
        body = parse_body(Feedback, request.data)
        run = runtime.owned_run(self.owner_id, oid(run_id))
        return self.ok({"feedback": feedback.save(run, body.rating, (body.comment or "").strip())})

    def delete(self, request, run_id):
        feedback.remove(runtime.owned_run(self.owner_id, oid(run_id)))
        return self.ok({"feedback": None})
