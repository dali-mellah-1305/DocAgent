"""JWT d'application et clés API d'intégration (README §16.12)."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import timedelta

import jwt
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission

from config.env import get_env
from core import errors
from core.mongo import get_db, now, oid


@dataclass
class User:
    id: str
    email: str
    display_name: str
    preferences: dict
    role: str = "user"

    is_authenticated = True

    @property
    def oid(self):
        return oid(self.id)

    @property
    def pk(self):
        return self.id


def user_from_doc(doc: dict) -> User:
    return User(str(doc["_id"]), doc["email"], doc["display_name"], doc.get("preferences", {}), doc.get("role", "user"))


def create_access_token(user_id: str) -> tuple[str, int]:
    env = get_env()
    ttl = env.jwt_access_ttl_minutes * 60
    issued = now()
    token = jwt.encode(
        {"sub": user_id, "iat": issued, "exp": issued + timedelta(seconds=ttl), "typ": "access"},
        env.jwt_secret,
        algorithm="HS256",
    )
    return token, ttl


class JWTAuthentication(BaseAuthentication):
    def authenticate(self, request):
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        try:
            claims = jwt.decode(header[7:], get_env().jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
        except jwt.PyJWTError as exc:
            raise errors.AuthRequired("Session expirée ou jeton invalide.") from exc
        if claims.get("typ") != "access":
            raise errors.AuthRequired()
        try:
            doc = get_db().users.find_one({"_id": oid(claims["sub"]), "disabled": {"$ne": True}})
        except errors.NotFound:
            doc = None
        if not doc:
            raise errors.AuthRequired()
        return user_from_doc(doc), None

    def authenticate_header(self, request):
        return "Bearer"


class IsAuthenticatedMongoUser(BasePermission):
    def has_permission(self, request, view):
        if request.user is None:
            raise errors.AuthRequired()
        return True


# --- Clés API -----------------------------------------------------------------

def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def generate_api_key() -> tuple[str, str]:
    prefix = f"dak_{secrets.token_hex(4)}"
    key = f"{prefix}_{secrets.token_urlsafe(32)[:32]}"
    return key, prefix


@dataclass
class ApiKeyContext:
    owner_id: object
    project_id: object
    key_id: str
    scopes: list


class ApiKeyAuthentication(BaseAuthentication):
    def authenticate(self, request):
        key = request.headers.get("X-DocAgent-Key", "")
        if not key:
            raise errors.ApiKeyInvalid()
        prefix = key[:12]
        project = get_db().projects.find_one({"api_keys.prefix": prefix})
        if project:
            digest = hash_key(key)
            for entry in project["api_keys"]:
                if entry["prefix"] == prefix and not entry.get("revoked_at") and hmac.compare_digest(entry["hash"], digest):
                    get_db().projects.update_one(
                        {"_id": project["_id"], "api_keys.key_id": entry["key_id"]},
                        {"$set": {"api_keys.$.last_used_at": now()}},
                    )
                    context = ApiKeyContext(project["owner_id"], project["_id"], entry["key_id"], entry["scopes"])
                    owner = get_db().users.find_one({"_id": project["owner_id"]})
                    if not owner or owner.get("disabled"):
                        break
                    return user_from_doc(owner), context
        raise errors.ApiKeyInvalid()

    def authenticate_header(self, request):
        return "X-DocAgent-Key"


def require_scope(request, scope: str) -> ApiKeyContext:
    context = request.auth
    if not isinstance(context, ApiKeyContext) or scope not in context.scopes:
        raise errors.ApiKeyInvalid()
    return context
