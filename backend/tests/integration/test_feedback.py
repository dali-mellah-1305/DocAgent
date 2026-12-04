"""Retours 👍/👎 sur les réponses de l'assistant et leur export."""

import json

from django.core.management import call_command

from tests.integration.conftest import register


def ask(client, document_id, prompt, **options):
    response = client.post(f"/api/v1/documents/{document_id}/workflows", {"prompt": prompt, **options}, format="json")
    assert response.status_code == 202, response.content
    return f"/api/v1/analyses/{response.json()['run_id']}"


def test_feedback_keeps_request_answer_and_judgment(client, demo_document, database, tmp_path):
    url = ask(client, demo_document["id"], "Quel est le budget du projet ?")
    run = client.get(url).json()
    assert run["status"] == "completed" and run["feedback"] is None

    assert register("feedback-other@example.org").post(f"{url}/feedback", {"rating": "up"},
                                                       format="json").status_code == 404
    assert client.post(f"{url}/feedback", {"rating": "meh"}, format="json").status_code == 400
    assert client.post(f"{url}/feedback", {"rating": "up", "comment": "x" * 1001}, format="json").status_code == 400

    response = client.post(f"{url}/feedback", {"rating": "down", "comment": " Il manque le second budget. "},
                           format="json")
    assert response.status_code == 200, response.content
    assert response.json()["feedback"]["rating"] == "down"
    stored = database.feedback.find_one({})
    assert stored["prompt"] == "Quel est le budget du projet ?"
    assert stored["comment"] == "Il manque le second budget."
    assert stored["output"] == run["result"]["answers"][0]["content"]
    assert [step["operation"] for step in stored["plan"]] == ["question_answering"]
    assert stored["status"] == "completed" and stored["prompt_versions"]

    # Changer d'avis met à jour le même retour.
    assert client.post(f"{url}/feedback", {"rating": "up"}, format="json").status_code == 200
    assert database.feedback.count_documents({}) == 1
    assert client.get(url).json()["feedback"]["rating"] == "up"
    assert database.feedback.find_one({})["comment"] is None

    target = tmp_path / "retours.jsonl"
    call_command("export_feedback", rating="up", output=str(target))
    lines = [json.loads(line) for line in target.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1 and lines[0]["rating"] == "up"
    assert lines[0]["case"]["prompt"] == "Quel est le budget du projet ?"
    assert lines[0]["case"]["operation"] == "question_answering"
    call_command("export_feedback", rating="down", output=str(target))
    assert target.read_text(encoding="utf-8") == ""

    assert client.delete(f"{url}/feedback").json()["feedback"] is None
    assert database.feedback.count_documents({}) == 0


def test_feedback_waits_for_the_answer_and_follows_the_document(client, demo_document, database):
    waiting = ask(client, demo_document["id"], "Aide", options={"plan_only": True})
    assert client.get(waiting).json()["status"] == "awaiting_input"
    assert client.post(f"{waiting}/feedback", {"rating": "down"}, format="json").status_code == 409

    url = ask(client, demo_document["id"], "Résume le document")
    assert client.post(f"{url}/feedback", {"rating": "up"}, format="json").status_code == 200
    assert database.feedback.find_one({})["output"]
    assert client.delete(f"/api/v1/documents/{demo_document['id']}").status_code == 204
    assert database.feedback.count_documents({}) == 0
