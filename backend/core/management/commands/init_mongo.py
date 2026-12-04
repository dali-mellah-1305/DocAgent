from django.core.management.base import BaseCommand

from core.mongo import get_db
from core.schema import init_database


class Command(BaseCommand):
    help = "Crée les collections, validateurs et index (idempotent)."

    def handle(self, *args, **options):
        init_database(get_db())
        self.stdout.write("MongoDB initialisé.")
