"""Accès MongoDB : un seul client par processus (README §16.4)."""

import threading
from datetime import UTC, datetime

from bson import ObjectId

from config.env import get_env
from core.errors import NotFound

_client = None
_lock = threading.Lock()


def get_client():
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                uri = get_env().mongodb_uri
                if uri.startswith("mongomock://"):  # tests sans serveur
                    import mongomock

                    _client = mongomock.MongoClient(tz_aware=True)
                else:
                    from pymongo import MongoClient

                    _client = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=3000, uuidRepresentation="standard")
    return _client


def get_db():
    return get_client()[get_env().mongodb_db]


def now() -> datetime:
    # MongoDB conserve la milliseconde : on tronque pour des allers-retours exacts.
    value = datetime.now(UTC)
    return value.replace(microsecond=value.microsecond // 1000 * 1000)


def oid(value) -> ObjectId:
    """Un identifiant invalide produit une 404."""
    if isinstance(value, ObjectId):
        return value
    if isinstance(value, str) and ObjectId.is_valid(value) and len(value) == 24:
        return ObjectId(value)
    raise NotFound()


def serialize(value):
    """ObjectId -> chaîne, datetime -> ISO 8601 UTC, _id -> id."""
    if isinstance(value, dict):
        return {("id" if k == "_id" else k): serialize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serialize(v) for v in value]
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return value
