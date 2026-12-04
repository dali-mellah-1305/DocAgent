import secrets
from typing import Literal

from pydantic import Field
from rest_framework.response import Response

from ai.templates_loader import load_templates
from core import errors
from core.api import API
from core.auth import generate_api_key, hash_key
from core.mongo import get_db, now, oid
from core.pagination import page_params, paginated
from core.validation import Body, parse_body


class NewProject(Body):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class NewKey(Body):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[Literal["process", "embed"]] = Field(min_length=1)


def public_project(project: dict) -> dict:
    keys = [{k: key.get(k) for k in ("key_id", "prefix", "name", "scopes", "created_at", "last_used_at", "revoked_at")}
            for key in project.get("api_keys", [])]
    return {**{k: project.get(k) for k in ("_id", "name", "description", "is_default", "settings", "created_at")},
            "api_keys": keys}


def add_api_key(project_id, owner_id, name: str, scopes: list[str]) -> dict:
    key, prefix = generate_api_key()
    key_id = f"key_{secrets.token_hex(6)}"
    result = get_db().projects.update_one(
        {"_id": project_id, "owner_id": owner_id},
        {"$push": {"api_keys": {"key_id": key_id, "prefix": prefix, "hash": hash_key(key), "name": name,
                                "scopes": sorted(set(scopes)), "created_at": now(), "last_used_at": None,
                                "revoked_at": None}}})
    if not result.matched_count:
        raise errors.NotFound("Projet introuvable.")
    return {"key_id": key_id, "api_key": key, "prefix": prefix, "scopes": sorted(set(scopes)),
            "warning": "Cette clé ne sera plus affichée. Conservez-la dans un gestionnaire de secrets."}


class ProjectsView(API):
    def get(self, request):
        page, size = page_params(request)
        query = {"owner_id": self.owner_id}
        cursor = get_db().projects.find(query).sort("created_at", 1).skip((page - 1) * size).limit(size)
        return self.ok(paginated([public_project(p) for p in cursor], page, size,
                                 get_db().projects.count_documents(query)))

    def post(self, request):
        body = parse_body(NewProject, request.data)
        timestamp = now()
        project = {"owner_id": self.owner_id, "name": body.name, "description": body.description, "is_default": False,
                   "settings": {"default_language": "fr", "default_template": None,
                                "ai": {"pii_masking": False, "allow_external_research": False}},
                   "api_keys": [], "created_at": timestamp, "updated_at": timestamp, "schema_version": 1}
        project["_id"] = get_db().projects.insert_one(project).inserted_id
        return self.ok(public_project(project), 201)


class ApiKeysView(API):
    def post(self, request, project_id):
        body = parse_body(NewKey, request.data)
        return self.ok(add_api_key(oid(project_id), self.owner_id, body.name, body.scopes), 201)


class ApiKeyView(API):
    def delete(self, request, project_id, key_id):
        result = get_db().projects.update_one(
            {"_id": oid(project_id), "owner_id": self.owner_id, "api_keys.key_id": key_id},
            {"$set": {"api_keys.$.revoked_at": now()}})
        if not result.matched_count:
            raise errors.NotFound("Clé introuvable.")
        return Response(status=204)


class TemplatesView(API):
    def get(self, request):
        return self.ok({"items": [t.public() for t in load_templates().values()]})
