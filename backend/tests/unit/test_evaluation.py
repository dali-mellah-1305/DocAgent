"""Commande eval_agents avec le fournisseur simulé, sur un corpus temporaire."""

import json

import pytest
from django.core.management import CommandError, call_command

from apps.workflows import evaluation

CV = """# CAMILLE MARTIN

Contact — Email : camille.martin@example.org

Certifications — Statistics (365 Data Science), Data Analyst in Python (DataCamp).
"""
CASES = """document: cv.md
template: descriptive_sheet
language: en
cases:
  - id: certifications
    prompt: extracter seulement les certif
    operation: extraction
    fields: [certifications]
    include: ["Statistics (365 Data Science)"]
    exclude: ["camille.martin@example.org"]
  - id: invente
    prompt: extracter seulement les certif
    include: ["Kubernetes"]
"""


@pytest.fixture
def corpus(tmp_path):
    folder = tmp_path / "corpus" / "cv"
    folder.mkdir(parents=True)
    (folder / "cv.md").write_text(CV, encoding="utf-8")
    (folder / "expected.yaml").write_text(CASES, encoding="utf-8")
    return tmp_path


def test_eval_agents_reports_failures_and_compares_with_the_previous_run(corpus):
    reports = corpus / "reports"
    with pytest.raises(CommandError, match="1 cas en échec"):
        call_command("eval_agents", corpus=str(corpus / "corpus"), output=str(reports))
    [first] = reports.glob("*.json")
    report = json.loads(first.read_text(encoding="utf-8"))
    assert report["provider"] == "mock" and report["totals"]["passed"] == 1
    failed = next(case for case in report["cases"] if case["status"] == "failed")
    assert failed["id"] == "cv/invente" and failed["failures"] == ["Absent de la réponse : « Kubernetes »."]
    passed = next(case for case in report["cases"] if case["status"] == "passed")
    assert passed["fields"] == ["certifications"] and passed["sources"] == 2
    assert first.with_suffix(".md").read_text(encoding="utf-8").count("| cv/") == 2

    first.rename(first.with_name("20000101-000000-mock.json"))
    call_command("eval_agents", corpus=str(corpus / "corpus"), output=str(reports), cases=["cv/certifications"])
    latest = json.loads(max(reports.glob("2*.json")).read_text(encoding="utf-8"))
    assert latest["comparison"] == {"file": "20000101-000000-mock.json", "regressions": [], "fixed": []}


def test_eval_corpus_rejects_unknown_keys(corpus):
    (corpus / "corpus" / "cv" / "expected.yaml").write_text(CASES.replace("include:", "includes:", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="includes"):
        evaluation.load(corpus / "corpus")


def test_shipped_corpus_is_valid():
    samples = evaluation.load()
    assert {sample.name for sample in samples} >= {"cv_camille", "rapport_smartcity", "cr_portail"}
    assert all(case.operation for sample in samples for case in sample.cases)
