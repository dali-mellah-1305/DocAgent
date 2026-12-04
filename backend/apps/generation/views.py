from typing import Literal

from pydantic import Field

from ai import extraction, orchestrator
from ai.context import block_text
from ai.providers.router import get_router
from ai.templates_loader import load_templates
from ai.verification import anchors as anchoring
from apps.analysis import runner
from apps.documents import service as documents
from apps.generation import service
from apps.suggestions import service as suggestions
from config.env import get_env
from core import errors
from core.api import AIView
from core.validation import Body, parse_body


class Selection(Body):
    block_id: str
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=4000)


class Action(Body):
    action: Literal["correct", "rephrase", "simplify", "plain_language", "shorten", "formal", "explain", "custom"]
    selection: Selection
    instruction: str = Field(default="", max_length=500)


class Restructure(Body):
    template_id: str
    use_answers: bool = True


class Summarize(Body):
    pass


class Extract(Body):
    template_id: str | None = None
    schema_: dict | None = Field(default=None, alias="schema")


def resolve_selection(doc: dict, selection: Selection) -> dict:
    block = next((b for b in documents.blocks_of(doc) if b["id"] == selection.block_id), None)
    if block is None or block["type"] in ("table", "code"):
        raise errors.ValidationFailed("La sélection doit porter sur un seul bloc de texte.")
    span = anchoring.locate(block_text(block), selection.quote, selection.start)
    if span is None:
        raise errors.ValidationFailed("Le passage sélectionné est introuvable. Enregistrez puis réessayez.")
    return {"block_id": block["id"], "start": span[0], "end": span[1], "quote": block_text(block)[span[0]:span[1]]}


class ActionsView(AIView):
    def post(self, request, document_id):
        body = parse_body(Action, request.data)
        if body.action == "custom" and not body.instruction.strip():
            raise errors.ValidationFailed("Précisez votre demande.")
        doc = documents.get_document(self.owner_id, document_id)
        selection = resolve_selection(doc, body.selection)

        def work(run):
            draft, message, record = orchestrator.targeted_action(
                get_router(), service.rendered(doc), selection, body.action, body.instruction.strip())
            stored = service.store_suggestions(doc, run["_id"], [draft] if draft else [])
            return (stored, message), {"action": body.action}, [record]

        (stored, message), run_id = service.run_sync(doc, "targeted_action", work)
        return self.ok({"run_id": run_id, "suggestions": [suggestions.public(s) for s in stored], "message": message})


class SummariesView(AIView):
    def get(self, request, document_id):
        doc = documents.get_document(self.owner_id, document_id)
        return self.ok({"summary": service.latest_summary(doc)})

    def post(self, request, document_id):
        parse_body(Summarize, request.data)
        doc = documents.get_document(self.owner_id, document_id)

        def work(run):
            summary, dropped, record = orchestrator.summarize(
                get_router(), service.rendered(doc), runner.pending_conflicts(self.owner_id, doc["_id"]))
            return (summary, dropped), {"summary": summary, "dropped_items": dropped}, [record]

        (summary, dropped), run_id = service.run_sync(doc, "summary", work)
        return self.ok({"run_id": run_id, "summary": summary, "dropped_items": dropped})


class RestructureView(AIView):
    def post(self, request, document_id):
        body = parse_body(Restructure, request.data)
        if body.template_id not in load_templates():
            raise errors.ValidationFailed("Modèle documentaire inconnu.")
        doc = documents.get_document(self.owner_id, document_id)
        run = runner.start_restructure(doc, body.template_id, body.use_answers)
        return self.ok({"run_id": run["_id"], "status": "queued"}, 202)


class ExtractionsView(AIView):
    def post(self, request, document_id):
        body = parse_body(Extract, request.data)
        doc = documents.get_document(self.owner_id, document_id)
        if body.schema_ is not None and body.template_id is not None:
            raise errors.ValidationFailed("Indiquez un modèle ou un schéma d'extraction.")
        schema = service.extraction_schema(body.schema_, body.template_id or doc.get("template_id"))
        if doc["stats"]["words"] > get_env().max_analysis_words:
            raise errors.DocumentTooLong()

        def work(_run):
            result, record = extraction.extract(get_router(), service.rendered(doc), schema)
            return result, {"extraction": result}, [record]

        result, _run_id = service.run_sync(doc, "extraction", work)
        return self.ok(result)
