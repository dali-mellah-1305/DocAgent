from pydantic import Field

from ai import orchestrator
from ai.providers.router import get_router
from apps.documents import service as documents
from apps.generation import service as generation
from apps.generation.views import Selection, resolve_selection
from apps.suggestions import service as suggestions
from core import errors
from core.api import API, AIView
from core.mongo import get_db, now, oid
from core.pagination import page_params, paginated
from core.validation import Body, parse_body


class NewConversation(Body):
    title: str = Field(default="", max_length=120)


class NewMessage(Body):
    content: str = Field(min_length=1, max_length=4000)
    selection: Selection | None = None


def _conversation(owner_id, conversation_id) -> dict:
    found = get_db().conversations.find_one({"_id": oid(conversation_id), "owner_id": owner_id})
    if not found:
        raise errors.NotFound("Conversation introuvable.")
    return found


def public_message(message: dict) -> dict:
    return {k: v for k, v in message.items() if k not in ("owner_id", "schema_version")}


class ConversationsView(API):
    def get(self, request, document_id):
        doc = documents.get_document(self.owner_id, document_id)
        page, size = page_params(request)
        query = {"document_id": doc["_id"], "owner_id": self.owner_id}
        cursor = get_db().conversations.find(query, {"owner_id": 0}).sort("updated_at", -1)
        return self.ok(paginated(list(cursor.skip((page - 1) * size).limit(size)), page, size,
                                 get_db().conversations.count_documents(query)))

    def post(self, request, document_id):
        body = parse_body(NewConversation, request.data)
        doc = documents.get_document(self.owner_id, document_id)
        timestamp = now()
        conversation = {"owner_id": self.owner_id, "document_id": doc["_id"], "title": body.title or "Conversation",
                        "message_count": 0, "last_message_at": None, "created_at": timestamp,
                        "updated_at": timestamp, "schema_version": 1}
        conversation["_id"] = get_db().conversations.insert_one(conversation).inserted_id
        return self.ok({k: conversation[k] for k in ("_id", "title", "created_at")}, 201)


class MessagesView(AIView):
    def get(self, request, conversation_id):
        conversation = _conversation(self.owner_id, conversation_id)
        page, size = page_params(request, default_size=100)
        query = {"conversation_id": conversation["_id"], "owner_id": self.owner_id}
        recent = request.query_params.get("order") == "recent"
        direction = -1 if recent else 1
        cursor = get_db().messages.find(query).sort([("created_at", direction), ("_id", direction)])
        items = [public_message(m) for m in cursor.skip((page - 1) * size).limit(size)]
        return self.ok(paginated(items[::-1] if recent else items, page, size,
                                 get_db().messages.count_documents(query)))

    def post(self, request, conversation_id):
        body = parse_body(NewMessage, request.data)
        content = body.content.strip()
        if not content:
            raise errors.ValidationFailed("Le message est vide.")
        conversation = _conversation(self.owner_id, conversation_id)
        doc = documents.get_document(self.owner_id, conversation["document_id"])
        selection = resolve_selection(doc, body.selection) if body.selection else None
        db = get_db()
        history = list(db.messages.find({"conversation_id": conversation["_id"], "owner_id": self.owner_id,
                                         "role": {"$ne": "notice"}}).sort("created_at", -1).limit(10))[::-1]

        def message(role: str, text: str, **extra) -> dict:
            item = {"conversation_id": conversation["_id"], "document_id": doc["_id"], "owner_id": self.owner_id,
                    "role": role, "content": text, "created_at": now(), "status": "ok", "schema_version": 1, **extra}
            item["_id"] = db.messages.insert_one(item).inserted_id
            db.conversations.update_one(
                {"_id": conversation["_id"]},
                {"$inc": {"message_count": 1}, "$set": {"last_message_at": now(), "updated_at": now()}})
            return item

        question = message("user", content, selection=selection)
        if conversation["message_count"] == 0:
            db.conversations.update_one({"_id": conversation["_id"]}, {"$set": {"title": content[:60]}})

        def work(run):
            answer, found, record = orchestrator.chat(get_router(), generation.rendered(doc), history, content, selection)
            stored = generation.store_suggestions(doc, run["_id"], found)
            return (answer, stored), {"response_type": answer["response_type"]}, [record]

        try:
            (answer, stored), run_id = generation.run_sync(doc, "chat_message", work)
        except errors.AppError as exc:
            message("notice", exc.message, status="error", error_code=exc.code)
            raise
        reply = message("assistant", answer["content"], response_type=answer["response_type"],
                        citations=answer["citations"], action=answer["action"],
                        suggestion_ids=[s["_id"] for s in stored], analysis_run_id=run_id)
        return self.ok({"user_message": public_message(question), "assistant_message": public_message(reply),
                        "suggestions": [suggestions.public(s) for s in stored]})
