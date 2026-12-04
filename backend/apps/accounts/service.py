from django.contrib.auth.hashers import check_password, make_password
from pymongo.errors import DuplicateKeyError

from core import errors
from core.mongo import get_db, now

_DUMMY_HASH = None


def create_user(email: str, password: str, display_name: str) -> dict:
    timestamp = now()
    user = {
        "email": email.lower(), "password_hash": make_password(password), "display_name": display_name.strip(),
        "role": "user", "preferences": {"theme": "system", "ui_language": "fr", "default_template": None},
        "disabled": False, "created_at": timestamp, "last_login_at": None, "schema_version": 1,
    }
    try:
        user["_id"] = get_db().users.insert_one(user).inserted_id
    except DuplicateKeyError as exc:
        raise errors.EmailUsed() from exc
    get_db().projects.insert_one({
        "owner_id": user["_id"], "name": "Mon espace", "description": None, "is_default": True,
        "settings": {"default_language": "fr", "default_template": None,
                     "ai": {"pii_masking": False, "allow_external_research": False}},
        "api_keys": [], "created_at": timestamp, "updated_at": timestamp, "schema_version": 1,
    })
    return user


def authenticate(email: str, password: str) -> dict:
    global _DUMMY_HASH
    user = get_db().users.find_one({"email": email.lower(), "disabled": {"$ne": True}})
    if not user:
        # Même coût de calcul que l'e-mail existe ou non.
        _DUMMY_HASH = _DUMMY_HASH or make_password("x" * 16)
        check_password(password, _DUMMY_HASH)
        raise errors.InvalidCredentials()
    if not check_password(password, user["password_hash"]):
        raise errors.InvalidCredentials()
    get_db().users.update_one({"_id": user["_id"]}, {"$set": {"last_login_at": now()}})
    return user


def delete_account(owner_id):
    db = get_db()
    for name in ("feedback", "messages", "conversations", "suggestions", "agent_runs", "analysis_runs", "exports",
                 "document_versions", "documents", "projects"):
        db[name].delete_many({"owner_id": owner_id})
    db.users.delete_one({"_id": owner_id})
