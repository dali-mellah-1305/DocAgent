from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ai.providers.router import get_router
from apps.workflows import evaluation
from config.env import get_env


class Command(BaseCommand):
    help = ("Évalue l'assistant sur le corpus fictif (tests/ai_eval/corpus) avec le fournisseur configuré. "
            "Appelle le vrai modèle : chaque exécution consomme du quota.")

    def add_arguments(self, parser):
        parser.add_argument("--case", action="append", dest="cases",
                            help="Cas à exécuter (« id » ou « dossier/id »), répétable.")
        parser.add_argument("--document", action="append", dest="documents",
                            help="Dossier du corpus à exécuter, répétable.")
        parser.add_argument("--corpus", default=str(evaluation.CORPUS), help="Dossier du corpus.")
        parser.add_argument("--output", default=str(evaluation.REPORTS), help="Dossier des rapports.")
        parser.add_argument("--list", action="store_true", dest="list_only", help="Liste les cas sans appeler le modèle.")

    def handle(self, *args, cases=None, documents=None, corpus=None, output=None, list_only=False, **options):
        try:
            samples = evaluation.load(Path(corpus), documents, cases)
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        if not samples:
            raise CommandError("Aucun cas ne correspond à la sélection.")
        if list_only:
            for sample in samples:
                for case in sample.cases:
                    self.stdout.write(f"{sample.name}/{case.id} — {case.prompt}")
            return
        count = sum(len(sample.cases) for sample in samples)
        self.stdout.write(f"{count} cas avec le fournisseur « {get_env().llm_provider} »…")

        def progress(result):
            label = {"passed": "OK    ", "failed": "ÉCHEC ", "error": "ERREUR"}[result["status"]]
            self.stdout.write(f"{label} {result['id']} ({result['duration_ms']} ms)")
            for failure in result["failures"]:
                self.stdout.write(f"         {failure}")

        report, path = evaluation.evaluate(get_router(), samples, Path(output), on_case=progress)
        totals = report["totals"]
        self.stdout.write(f"\n{totals['passed']} / {totals['cases']} cas réussis. Rapport : {path.with_suffix('.md')}")
        if comparison := report["comparison"]:
            if comparison["regressions"]:
                self.stdout.write(f"Régressions depuis {comparison['file']} : {', '.join(comparison['regressions'])}")
            if comparison["fixed"]:
                self.stdout.write(f"Corrigés depuis {comparison['file']} : {', '.join(comparison['fixed'])}")
        if totals["passed"] != totals["cases"]:
            raise CommandError(f"{totals['cases'] - totals['passed']} cas en échec ou en erreur.")
