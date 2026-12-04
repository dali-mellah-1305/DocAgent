"""Parcours de démonstration (README §31) avec le fournisseur simulé."""

import io
from concurrent.futures import Future

from docx import Document as Docx
from rest_framework.test import APIClient

from ai import config
from apps.analysis import runner
from tests.integration.conftest import DEMO, PASSWORD, register


def analyze(client, document_id):
    response = client.post(f"/api/v1/documents/{document_id}/analyses", {}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(response.json()["poll_url"]).json()
    assert run["status"] == "completed", run
    return run


def pending(client, document_id, **params):
    response = client.get(f"/api/v1/documents/{document_id}/suggestions", params)
    assert response.status_code == 200, response.content
    return response.json()["items"]


def test_full_flow(client, demo_document):
    document_id = demo_document["id"]
    base = f"/api/v1/documents/{document_id}"
    assert demo_document["health"] is None or demo_document["health"]["global"] is None

    run = analyze(client, document_id)
    assert run["result"]["suggestion_counts"]["total"] > 0
    items = pending(client, document_id)
    kinds = {s["kind"] for s in items}
    assert {"replace", "resolve_choice", "question"} <= kinds
    contradictions = [s for s in items if s["kind"] == "resolve_choice"]
    assert len(contradictions) == 2, [s["title"] for s in contradictions]

    health = client.get(f"{base}/health").json()
    assert 0 <= health["global"] <= 100
    check = client.get(f"{base}/publish-check").json()
    assert check

    # Accepter une correction.
    correction = next(s for s in items if s["category"] == "grammar")
    response = client.post(f"/api/v1/suggestions/{correction['id']}/accept", {}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["document"]["revision"] == demo_document["revision"] + 1
    again = client.post(f"/api/v1/suggestions/{correction['id']}/accept", {}, format="json")
    assert again.status_code == 409

    # Résoudre une contradiction : version de secours.
    choice = contradictions[0]
    response = client.post(f"/api/v1/suggestions/{choice['id']}/accept",
                           {"option_id": choice["options"][0]["option_id"]}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["backup_version_id"]

    # Répondre à une question : la réponse est insérée telle quelle.
    question = next(s for s in pending(client, document_id)
                    if s["kind"] == "question" and s["question"].get("insert"))
    response = client.post(f"/api/v1/suggestions/{question['id']}/answer",
                           {"answer": "12 janvier 2026"}, format="json")
    assert response.status_code == 200, response.content
    document = client.get(base).json()
    assert any("12 janvier 2026" in b.get("text", "") for b in document["blocks"])

    # Rejet puis traitement en lot.
    some = pending(client, document_id)
    rejected = some[0]
    assert client.post(f"/api/v1/suggestions/{rejected['id']}/reject", {"reason": "other"},
                       format="json").status_code == 200
    response = client.post(f"{base}/suggestions/batch",
                           {"action": "accept", "filter": {"family": ["corrections", "clarity"]}}, format="json")
    assert response.status_code == 200, response.content
    assert any(r["outcome"] == "applied" for r in response.json()["results"])

    # Synthèse.
    response = client.post(f"{base}/summaries", {}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["summary"]["executive_summary"]
    assert response.json()["summary"]["open_questions"][0]["source_block_ids"]
    assert client.get(f"{base}/summaries").json()["summary"]

    # Restructuration : la proposition ne modifie pas le document avant validation.
    before = client.get(base).json()
    response = client.post(f"{base}/restructure", {"template_id": "meeting_minutes"}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    version_id = run["result"]["proposal_version_id"]
    assert client.get(base).json()["revision"] == before["revision"]
    proposal = client.get(f"{base}/versions/{version_id}").json()
    assert proposal["proposal"]["status"] == "pending"
    response = client.post(f"{base}/versions/{version_id}/restore", {}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["backup_version_id"]
    assert client.get(f"{base}/versions").json()["total"] >= 3

    # Exports.
    for fmt in ("md", "txt", "json", "docx"):
        response = client.post(f"{base}/exports",
                               {"format": fmt, "include": {"summary": True, "change_log": True, "metadata": True}},
                               format="json")
        assert response.status_code == 200, (fmt, response.content)
        assert "attachment" in response["Content-Disposition"]
        if fmt == "docx":
            assert Docx(io.BytesIO(response.content)).paragraphs
        else:
            assert "Participants" in response.content.decode()


def test_targeted_action_and_assistant(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    block = next(b for b in demo_document["blocks"] if "participant ont" in b.get("text", ""))
    quote = "Les participant ont rappelé"
    start = block["text"].index(quote)
    selection = {"block_id": block["id"], "start": start, "end": start + len(quote), "quote": quote}
    response = client.post(f"{base}/actions", {"action": "correct", "selection": selection}, format="json")
    assert response.status_code == 200, response.content
    assert response.json()["suggestions"][0]["replacement"] == "Les participants ont rappelé"

    conversation = client.post(f"{base}/conversations", {}, format="json").json()
    url = f"/api/v1/conversations/{conversation['id']}/messages"
    for text, kind in (("Quelles sont les actions ?", "answer"), ("Corrige les fautes", "suggestions"),
                       ("Quelle est la météo ?", "out_of_scope")):
        response = client.post(url, {"content": text}, format="json")
        assert response.status_code == 200, response.content
        assert response.json()["assistant_message"]["response_type"] == kind
    assert client.get(url).json()["total"] == 6
    scoped = client.post(url, {"content": "Corrige uniquement ce passage.", "selection": selection}, format="json")
    assert scoped.status_code == 200, scoped.content
    scoped_suggestions = scoped.json()["suggestions"]
    assert scoped_suggestions
    assert all(a["block_id"] == selection["block_id"] and selection["start"] <= a["start"] <= a["end"] <= selection["end"]
               for s in scoped_suggestions for a in s["anchors"])

    summary = client.post(url, {"content": "Résume uniquement le passage.", "selection": selection}, format="json")
    assert summary.status_code == 200, summary.content
    message = summary.json()["assistant_message"]
    assert message["action"] is None
    assert message["citations"] == [{"block_id": selection["block_id"], "quote": selection["quote"]}]


def test_autosave_conflict(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    blocks = demo_document["blocks"]
    blocks[1]["text"] += " Ajout."
    first = client.patch(base, {"revision": demo_document["revision"], "blocks": blocks}, format="json")
    assert first.status_code == 200, first.content
    stale = client.patch(base, {"revision": demo_document["revision"], "blocks": blocks}, format="json")
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "REVISION_CONFLICT"


def test_import(client):
    upload = io.BytesIO(DEMO.encode())
    upload.name = "cr.md"
    response = client.post("/api/v1/documents/import", {"file": upload}, format="multipart")
    assert response.status_code == 201, response.content
    assert response.json()["import_report"]["format"] == "markdown"
    bad = io.BytesIO(b"MZ\x90\x00binaire")
    bad.name = "virus.pdf"
    response = client.post("/api/v1/documents/import", {"file": bad}, format="multipart")
    assert response.status_code in (400, 415, 422), response.content


def test_isolation_between_users(client, demo_document):
    other = register("bob@example.org")
    document_id = demo_document["id"]
    analyze(client, document_id)
    suggestion = pending(client, document_id)[0]
    version_id = client.get(f"/api/v1/documents/{document_id}/versions").json()["items"][0]["id"]
    base = f"/api/v1/documents/{document_id}"
    for method, url in (("get", base), ("delete", base), ("get", f"{base}/suggestions"), ("get", f"{base}/health"),
                        ("get", f"{base}/versions/{version_id}"), ("get", f"{base}/publish-check")):
        assert getattr(other, method)(url).status_code == 404, url
    assert other.post(f"/api/v1/suggestions/{suggestion['id']}/accept", {}, format="json").status_code == 404
    assert other.post(f"{base}/exports", {"format": "md"}, format="json").status_code == 404
    assert other.get("/api/v1/documents").json()["total"] == 0
    assert APIClient().get(base).status_code == 401


def test_auth_and_account_deletion(client, demo_document, database):
    login = APIClient().post("/api/v1/auth/login", {"email": "ALICE@example.org", "password": PASSWORD},
                             format="json")
    assert login.status_code == 200, login.content
    wrong = APIClient().post("/api/v1/auth/login", {"email": "alice@example.org", "password": "x" * 12},
                             format="json")
    assert wrong.status_code == 401
    assert "password_hash" not in str(client.get("/api/v1/auth/me").json())
    assert client.delete("/api/v1/auth/me").status_code == 204
    for name in ("users", "projects", "documents", "document_versions"):
        assert database[name].count_documents({}) == 0, name
    assert client.get("/api/v1/auth/me").status_code == 401


def test_integration_api(client, database, monkeypatch):
    project = client.get("/api/v1/projects").json()["items"][0]
    created = client.post(f"/api/v1/projects/{project['id']}/api-keys",
                          {"name": "hôte", "scopes": ["process"]}, format="json")
    assert created.status_code == 201, created.content
    key = created.json()["api_key"]
    assert key not in str(client.get("/api/v1/projects").json())

    host = APIClient()
    host.credentials(HTTP_X_DOCAGENT_KEY=key)
    payload = {"contract_version": "1.0", "external_ref": "form-1", "mode": "sync",
               "tasks": ["analyze", "summarize", "restructure", "extract"],
               "document": {"title": "Réunion", "format": "markdown", "content": DEMO,
                            "template_id": "meeting_minutes"}}
    response = host.post("/api/v1/integrations/process", payload, format="json")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["status"] == "completed", body
    assert body["issues"] and body["missing_information"] and body["summary"]
    assert body["structured_document"]["markdown"]
    assert body["extraction"]["data"]["actions"][0]["owner"] == "Karim"
    document = database.documents.find_one({"external_ref": "form-1"})
    document_url = f"/api/v1/documents/{body['document_id']}"
    health = client.get(f"{document_url}/health").json()
    assert health["checklist"]
    assert health["basis"]["analysis_run_id"] == body["health_score"]["basis"]["analysis_run_id"]

    pending_work = []
    monkeypatch.setattr(runner, "_submit", lambda work, *args: pending_work.append((work, args)) or Future())
    monkeypatch.setattr(config, "SYNC_TIMEOUT_S", 0)
    queued = host.post("/api/v1/integrations/process", payload, format="json")
    assert queued.status_code == 202, queued.content
    blocked = host.post("/api/v1/integrations/process", payload, format="json")
    assert blocked.status_code == 409
    assert client.get(document_url).json()["revision"] == document["revision"] + 1

    work, args = pending_work.pop()
    work(*args)
    assert host.get(queued.json()["poll_url"]).json()["status"] == "completed"
    previous = host.get(f"/api/v1/integrations/jobs/{body['job_id']}").json()
    assert previous["health_score"] == body["health_score"]

    monkeypatch.setattr(runner, "_submit", lambda work, *args: work(*args))
    again = host.post("/api/v1/integrations/process", payload, format="json").json()
    assert again["document_id"] == body["document_id"]
    assert host.get(f"/api/v1/integrations/jobs/{body['job_id']}").status_code == 200

    assert client.delete(f"/api/v1/projects/{project['id']}/api-keys/{created.json()['key_id']}").status_code == 204
    assert host.post("/api/v1/integrations/process", payload, format="json").status_code == 401


def test_stale_proposal_preserves_current_document(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    generated = client.post(f"{base}/restructure", {"template_id": "meeting_minutes"}, format="json")
    assert generated.status_code == 202, generated.content
    run = client.get(f"/api/v1/analyses/{generated.json()['run_id']}").json()
    version_id = run["result"]["proposal_version_id"]
    blocks = demo_document["blocks"]
    blocks[1]["text"] += " Ajout à conserver."
    saved = client.patch(base, {"revision": demo_document["revision"], "blocks": blocks}, format="json")
    assert saved.status_code == 200, saved.content
    refused = client.post(f"{base}/versions/{version_id}/restore", {}, format="json")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "REVISION_CONFLICT"
    assert client.get(base).json()["blocks"] == blocks
    assert client.get(f"{base}/versions/{version_id}").json()["proposal"]["status"] == "pending"


def test_extraction_returns_sources_without_editing_document(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    response = client.post(f"{base}/extractions", {"template_id": "meeting_minutes"}, format="json")
    assert response.status_code == 200, response.content
    result = response.json()
    assert result["data"]["actions"][0] == {
        "action": "développer le paiement en ligne", "owner": "Karim", "due": None,
    }
    owner = next(field for field in result["fields"] if field["path"] == "actions[0].owner")
    assert owner["status"] == "found" and owner["source"]["quote"] in demo_document["blocks"][8]["text"]
    due = next(field for field in result["fields"] if field["path"] == "actions[0].due")
    assert due["status"] == "missing" and due["source"] is None
    assert client.get(base).json()["revision"] == demo_document["revision"]
    invalid = client.post(f"{base}/extractions", {"schema": {"$ref": "example"}}, format="json")
    assert invalid.status_code == 400


def test_health_endpoints_and_errors(client):
    assert APIClient().get("/api/v1/health").status_code == 200
    assert APIClient().get("/api/v1/health/ready").status_code == 200
    missing = client.get("/api/v1/documents/ffffffffffffffffffffffff").json()
    assert missing["error"]["code"] == "NOT_FOUND" and missing["error"]["request_id"]
    assert client.get("/api/v1/nope").status_code == 404
    assert client.get("/api/v1/documents/not-an-id").status_code in (400, 404)
    assert client.get("/api/v1/templates").json()["items"]


def test_workflow_detailed_summary_remains_read_only(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    queued = client.post(f"{base}/workflows", {"prompt": "je veux un resumer plus detaille"}, format="json")
    assert queued.status_code == 202, queued.content
    job = queued.json()
    url = f"/api/v1/analyses/{job['run_id']}"
    run = client.get(url).json()
    assert run["status"] == "completed", run
    assert run["workflow"]["detail_level"] == "detailed"
    assert run["result"]["channels"] == ["summary"]
    assert len(run["result"]["summary"]["executive_summary"]) > 3
    assert run["usage"]["llm_calls"] == 1

    followup = client.post(f"{base}/workflows", {"prompt": "plus détaillé", "conversation_id": job["conversation_id"]},
                           format="json").json()
    result = client.get(f"/api/v1/analyses/{followup['run_id']}").json()
    assert result["workflow"]["detail_level"] == "detailed"
    assert result["result"]["summary"]
    assert client.get(base).json()["revision"] == demo_document["revision"]
    assert not pending(client, demo_document["id"])


def test_workflow_plan_clarification_and_isolation(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    queued = client.post(f"{base}/workflows", {"prompt": "Aide", "options": {"plan_only": True}}, format="json").json()
    url = f"/api/v1/analyses/{queued['run_id']}"
    waiting = client.get(url).json()
    assert waiting["status"] == "awaiting_input", waiting
    assert waiting["workflow"]["interrupt"]["type"] == "clarification"
    other = register("workflow-other@example.org")
    assert other.post(f"{url}/resume", {"answer": "Corrige"}, format="json").status_code == 404
    assert client.post(f"{url}/resume", {"answer": "Corrige les fautes"}, format="json").status_code == 202
    done = client.get(url).json()
    assert done["status"] == "completed", done
    assert [step["operation"] for step in done["workflow"]["plan"]] == ["correction"]
    assert not pending(client, demo_document["id"])
    assert client.post(f"{url}/cancel", {}, format="json").status_code == 409


def test_workflow_correction_scope_and_read_only_policy(client, demo_document):
    base = f"/api/v1/documents/{demo_document['id']}"
    block = next(b for b in demo_document["blocks"] if "Les participant ont" in b.get("text", ""))
    quote = "Les participant ont rappelé"
    start = block["text"].index(quote)
    selection = {"block_id": block["id"], "quote": quote, "start": start, "end": start + len(quote)}
    prompt = {"prompt": "Corrige les fautes", "selection": selection}
    queued = client.post(f"{base}/workflows", prompt, format="json").json()
    run = client.get(f"/api/v1/analyses/{queued['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["result"]["channels"] == ["suggestions"]
    corrected = pending(client, demo_document["id"])[0]
    assert corrected["anchors"][0]["start"] == start
    assert corrected["anchors"][0]["block_id"] == block["id"]
    assert client.get(base).json()["revision"] == demo_document["revision"]

    prompt["prompt"] += " sans modifier le document."
    queued = client.post(f"{base}/workflows", prompt, format="json").json()
    run = client.get(f"/api/v1/analyses/{queued['run_id']}").json()
    assert run["result"]["channels"] == ["report"]
    assert run["result"]["suggestion_ids"] == []
    assert any(item["code"] == "READ_ONLY" for item in run["workflow"]["policy_adjustments"])


def test_workflow_extracts_requested_fields_from_free_text(client):
    doc = client.post("/api/v1/documents", {
        "title": "Projet Atlas", "content": "Léa Dubois pilote le projet.\n\nLivraison prévue le 12 mars 2027.",
        "format": "text", "template_id": "free_text",
    }, format="json").json()
    base = f"/api/v1/documents/{doc['id']}"
    response = client.post(f"{base}/workflows", {"prompt": "Extrais les responsables et les échéances."}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["result"]["channels"] == ["report"]
    fields = {item["path"]: item for item in run["result"]["reports"][0]["fields"] if item["status"] == "found"}
    assert fields["owners[0]"]["source"]["quote"] == "Léa Dubois"
    assert fields["deadlines[0]"]["source"]["quote"] == "12 mars 2027"
    assert fields["deadlines[0]"]["source"]["block_id"] == doc["blocks"][1]["id"]
    assert run["usage"]["llm_calls"] == 1
    assert client.get(base).json()["revision"] == doc["revision"]


def test_workflow_extracts_only_certifications_from_a_profile(client):
    doc = client.post("/api/v1/documents", {
        "title": "Profil", "format": "text", "template_id": "descriptive_sheet",
        "content": "Camille Martin\n\nContact — Email : camille@example.org — Téléphone : 01 02 03 04 05\n\n"
                   "Certifications — Statistics (365 Data Science), Data Analyst in Python (DataCamp).",
    }, format="json").json()
    base = f"/api/v1/documents/{doc['id']}"
    response = client.post(f"{base}/workflows", {"prompt": "extracter seulement les certif"}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    fields = run["result"]["reports"][0]["fields"]
    assert {item["path"] for item in fields} == {"certifications[0]", "certifications[1]"}
    assert [item["source"]["quote"] for item in fields] == [
        "Statistics (365 Data Science)", "Data Analyst in Python (DataCamp)"]
    assert all(item["source"]["block_id"] == doc["blocks"][2]["id"] for item in fields)


def test_workflow_extracts_only_skills_without_an_intent_call(client):
    doc = client.post("/api/v1/documents", {
        "title": "Profil", "format": "text", "template_id": "descriptive_sheet",
        "content": "Camille Martin\n\nContact — Email : camille@example.org — Phone : 01 02 03 04 05\n\n"
                   "Programming Languages & Technologies : Python, SQL, Power BI\n\n"
                   "Languages — French (Native), English (Fluent, C1). Interests — Chess, Hiking.",
    }, format="json").json()
    response = client.post(f"/api/v1/documents/{doc['id']}/workflows", {"prompt": "les skills"}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["usage"]["llm_calls"] == 1
    fields = run["result"]["reports"][0]["fields"]
    assert [(item["path"], item["value"]) for item in fields] == [
        ("skills[0]", "Python"), ("skills[1]", "SQL"), ("skills[2]", "Power BI")]

    response = client.post(f"/api/v1/documents/{doc['id']}/workflows", {"prompt": "les langues"}, format="json")
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert [item["value"] for item in run["result"]["reports"][0]["fields"]] == [
        "French (Native)", "English (Fluent, C1)"]


def test_workflow_answers_a_french_question_on_a_long_english_document(client):
    intro = "The SmartCity AI project is an innovative initiative designed to improve urban management."
    logs = "\n\n".join(f"Maintenance log {number}: " + "sensors were inspected and calibrated overnight. " * 9
                       for number in range(12))
    doc = client.post("/api/v1/documents", {
        "title": "SmartCity AI", "format": "text", "content": f"SmartCity AI\n\n{intro}\n\n{logs}",
    }, format="json").json()
    response = client.post(f"/api/v1/documents/{doc['id']}/workflows", {"prompt": "idee de projet quel est"},
                           format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["result"]["retrieval"][0]["passages"] >= 1
    answer = run["result"]["answers"][0]
    assert answer["citations"] == [{"block_id": doc["blocks"][1]["id"], "quote": intro}]


def test_workflow_reads_numbered_sections_without_asking(client):
    doc = client.post("/api/v1/documents", {
        "title": "Rapport", "format": "markdown",
        "content": "# Rapport\n\n## 1. Introduction\n\nLe projet démarre.\n\n## 5. Architecture\n\n"
                   "Le backend utilise Django.\n\n## 6. IA\n\nLe backend utilise Flask.\n\n## 7. Budget\n\nBudget serré.",
    }, format="json").json()
    prompt = "Identify all contradictions between Sections 5 and 6. Cite the original statements."
    response = client.post(f"/api/v1/documents/{doc['id']}/workflows", {"prompt": prompt}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["workflow"]["interrupt"] is None
    assert [(step["operation"], step["scope"]) for step in run["workflow"]["plan"]] == [
        ("consistency_check", "Sections 5, 6")]


def test_workflow_writes_a_cover_letter_from_a_profile_without_editing_it(client):
    doc = client.post("/api/v1/documents", {
        "title": "Profil", "format": "text", "template_id": "descriptive_sheet",
        "content": "Camille Martin\n\nData engineering student skilled in Python, SQL and Spark.\n\n"
                   "Certifications — Statistics (365 Data Science), Data Analyst in Python (DataCamp).",
    }, format="json").json()
    response = client.post(f"/api/v1/documents/{doc['id']}/workflows",
                           {"prompt": "tu peux transformer cv en lettre de motivation"}, format="json")
    assert response.status_code == 202, response.content
    run = client.get(f"/api/v1/analyses/{response.json()['run_id']}").json()
    assert run["status"] == "completed", run
    assert run["workflow"]["interrupt"] is None and run["usage"]["llm_calls"] == 1
    answer = run["result"]["answers"][0]
    assert "[À COMPLÉTER : nom de l'entreprise]" in answer["content"]
    assert answer["content"].endswith("À compléter : nom de l'entreprise.")
    assert answer["citations"][0] == {"block_id": doc["blocks"][1]["id"],
                                      "quote": "Data engineering student skilled in Python, SQL and Spark."}
    assert client.get(f"/api/v1/documents/{doc['id']}").json()["revision"] == doc["revision"]


def test_workflow_rejects_another_users_reference(client, demo_document):
    other = register("ref-owner@example.org")
    reference = other.post("/api/v1/documents", {
        "title": "Référence privée", "content": "Budget confidentiel.", "format": "text",
    }, format="json").json()
    response = client.post(f"/api/v1/documents/{demo_document['id']}/workflows", {
        "prompt": "Compare le budget avec le document de référence.", "source_ids": [reference["id"]],
    }, format="json")
    assert response.status_code == 404
