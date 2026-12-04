import json
import sys

from django.core.management.base import BaseCommand, CommandError

from core.mongo import get_db, serialize


class Command(BaseCommand):
    help = ("Exporte les retours 👍/👎 en JSON Lines (une ligne par retour) pour les relire et en tirer "
            "des cas d'évaluation. Le fichier contient les demandes et les réponses des utilisateurs.")

    def add_arguments(self, parser):
        parser.add_argument("--rating", choices=["up", "down"], help="Seulement les 👍 (up) ou les 👎 (down).")
        parser.add_argument("--email", help="Seulement les retours de ce compte.")
        parser.add_argument("--output", help="Fichier de sortie (sortie standard par défaut).")

    def handle(self, *args, rating=None, email=None, output=None, **options):
        db = get_db()
        query = {}
        if rating:
            query["rating"] = rating
        if email:
            user = db.users.find_one({"email": email.strip().lower()}, {"_id": 1})
            if not user:
                raise CommandError("Aucun compte avec cet e-mail.")
            query["owner_id"] = user["_id"]
        stream = open(output, "w", encoding="utf-8", newline="\n") if output else sys.stdout
        count = 0
        try:
            for item in db.feedback.find(query).sort("updated_at", -1):
                record = serialize(item)
                record["case"] = {  # point de départ pour tests/ai_eval/corpus/<dossier>/expected.yaml
                    "id": f"retour_{record['id'][-6:]}", "prompt": item.get("prompt") or "",
                    "operation": next((step["operation"] for step in item.get("plan") or []), None),
                }
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                count += 1
        finally:
            if output:
                stream.close()
        if output:
            self.stdout.write(f"{count} retour(s) exporté(s) dans {output}.")
