from django.core.management.base import BaseCommand, CommandError

from apps.projects.views import add_api_key
from core.mongo import get_db, oid


class Command(BaseCommand):
    help = "Crée une clé API d'intégration pour un projet."

    def add_arguments(self, parser):
        parser.add_argument("--project", help="Identifiant du projet")
        parser.add_argument("--email", help="Projet par défaut de ce compte (à la place de --project)")
        parser.add_argument("--name", required=True)
        parser.add_argument("--scopes", default="process")

    def handle(self, *args, project=None, email=None, name="", scopes="process", **options):
        found = None
        if project:
            found = get_db().projects.find_one({"_id": oid(project)})
        elif email:
            user = get_db().users.find_one({"email": email.lower()})
            found = user and get_db().projects.find_one({"owner_id": user["_id"], "is_default": True})
        if not found:
            raise CommandError("Projet introuvable (--project ou --email).")
        wanted = [s.strip() for s in scopes.split(",") if s.strip()]
        if not wanted or set(wanted) - {"process", "embed"}:
            raise CommandError("Portées valides : process, embed.")
        created = add_api_key(found["_id"], found["owner_id"], name, wanted)
        self.stdout.write(f"Clé (affichée une seule fois) : {created['api_key']}")
