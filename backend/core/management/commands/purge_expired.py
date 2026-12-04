from datetime import timedelta

from django.core.management.base import BaseCommand

from apps.documents import service as documents
from config.env import get_env
from core.mongo import get_db, now


class Command(BaseCommand):
    help = "Supprime les documents inactifs depuis DOCUMENT_RETENTION_DAYS jours."

    def handle(self, *args, **options):
        days = get_env().document_retention_days
        if not days:
            self.stdout.write("Conservation illimitée (DOCUMENT_RETENTION_DAYS=0).")
            return
        expired = list(get_db().documents.find({"updated_at": {"$lt": now() - timedelta(days=days)}},
                                               {"owner_id": 1}))
        for doc in expired:
            documents.delete_document(doc["owner_id"], doc["_id"])
        self.stdout.write(f"{len(expired)} document(s) supprimé(s).")
