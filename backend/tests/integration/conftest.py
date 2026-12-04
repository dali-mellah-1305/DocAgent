import pytest
from rest_framework.test import APIClient

from config.env import ROOT
from core.mongo import get_client, get_db
from core.schema import init_database

PASSWORD = "mot-de-passe-de-test"
DEMO = (ROOT / "tests" / "fixtures" / "demo" / "cr_portail.md").read_text(encoding="utf-8")


@pytest.fixture(autouse=True)
def database():
    assert get_db().name == "docagent_test"
    get_client().drop_database("docagent_test")
    init_database(get_db())
    yield get_db()
    get_client().drop_database("docagent_test")


def register(email: str) -> APIClient:
    client = APIClient()
    response = client.post("/api/v1/auth/register",
                           {"email": email, "password": PASSWORD, "display_name": "Test"}, format="json")
    assert response.status_code == 201, response.content
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
    return client


@pytest.fixture
def client():
    return register("alice@example.org")


@pytest.fixture
def demo_document(client):
    response = client.post("/api/v1/documents",
                           {"title": "CR réunion portail", "content": DEMO, "format": "markdown",
                            "template_id": "meeting_minutes"}, format="json")
    assert response.status_code == 201, response.content
    return response.json()
