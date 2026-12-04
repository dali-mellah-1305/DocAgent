import secrets

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand

from apps.accounts import service as accounts
from apps.documents import segmentation
from apps.documents import service as documents
from config.env import ROOT
from core.mongo import get_db

EMAIL = "demo@docagent.local"
DEMO = ROOT / "tests" / "fixtures" / "demo" / "cr_portail.md"


class Command(BaseCommand):
    help = "Crée le compte et le document de démonstration (fictifs)."

    def add_arguments(self, parser):
        parser.add_argument("--password", help="Mot de passe du compte de démo (aléatoire par défaut).")

    def handle(self, *args, password=None, **options):
        password = password or secrets.token_urlsafe(12)
        if len(password) < 12:
            self.stderr.write("Le mot de passe doit compter au moins 12 caractères.")
            return
        user = get_db().users.find_one({"email": EMAIL})
        if user:
            get_db().users.update_one({"_id": user["_id"]}, {"$set": {"password_hash": make_password(password)}})
        else:
            user = accounts.create_user(EMAIL, password, "Compte de démonstration")
        if DEMO.exists() and not get_db().documents.find_one({"owner_id": user["_id"], "title": "CR réunion portail"}):
            documents.create_document(user["_id"], segmentation.from_markdown(DEMO.read_text(encoding="utf-8")),
                                      title="CR réunion portail", template_id="meeting_minutes")
        self.stdout.write(f"Compte de démonstration : {EMAIL}\nMot de passe : {password}")
