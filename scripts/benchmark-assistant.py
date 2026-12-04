"""Mesures reproductibles sur des documents fictifs et un compte éphémère."""

import argparse
import json
import time
import uuid
from pathlib import Path

import httpx

ATLAS = """Présentation du projet Atlas.

Les participant ont confirmé la livraison du projet Atlas le 12 mars 2027. Léa Dubois est responsable de la livraison.

La décision finale a été validée. Karim prépare les tests de réception avant le 5 mars 2027.

Le choix du lieu de formation reste ouvert.
"""
LONG_ATLAS = ATLAS + "\n\n" + "\n\n".join(
    f"Chantier annexe {i}. Les équipes archivistes ont décrit le classement des dossiers internes. "
    "Elles suivent un calendrier propre aux archives et organisent une formation locale. "
    "Une réunion technique a présenté les bonnes pratiques de conservation des supports physiques et des courriers."
    for i in range(1, 41)
)
CASES = {
    "question_longue": (LONG_ATLAS, "Quelle est la date de livraison du projet Atlas ?", "answer", "12 mars 2027"),
    "correction_ciblee": (
        ATLAS, "Corrige uniquement les fautes du deuxième paragraphe sans modifier le reste du document.",
        "suggestions", "",
    ),
    "extraction_libre": (ATLAS, "Extrais les responsables et les échéances.", "report", "12 mars 2027"),
    "resume_detaille": (ATLAS, "je veux un resumer plus detaille", "summary", ""),
}


def create_doc(client: httpx.Client, text: str):
    return client.post("/documents", json={
        "title": "Projet Atlas fictif", "content": text, "format": "text", "template_id": "free_text",
    }).raise_for_status().json()


def benchmark(client: httpx.Client, name: str) -> dict:
    text, prompt, channel, expected = CASES[name]
    doc = create_doc(client, text)
    base = f"/documents/{doc['id']}"
    started = time.perf_counter()
    job = client.post(f"{base}/workflows", json={"prompt": prompt}).raise_for_status().json()
    url = f"/analyses/{job['run_id']}"
    while True:
        run = client.get(url).raise_for_status().json()
        if run["status"] not in ("queued", "running"):
            break
        if time.perf_counter() - started > 100:
            client.post(f"{url}/cancel", json={})
            break
        time.sleep(0.25)
    elapsed = round((time.perf_counter() - started) * 1000)
    result = run.get("result") or {}
    channels = result.get("channels", [])
    attributed = json.dumps(result.get("answers", []) if channel == "answer" else result.get("reports", []),
                             ensure_ascii=False)
    passed = channel in channels and (not expected or expected in attributed)
    if channel == "suggestions":
        canonical = next(block["id"] for block in doc["blocks"] if "Les participant ont" in block.get("text", ""))
        suggestions = client.get(f"{base}/suggestions", params={"run_id": job["run_id"]}).raise_for_status().json()
        passed = passed and bool(suggestions["items"]) and all(
            anchor["block_id"] == canonical for item in suggestions["items"] for anchor in item["anchors"])
    revision = client.get(base).raise_for_status().json()["revision"]
    return {
        "case": name, "status": run["status"], "success": passed and revision == doc["revision"],
        "duration_ms": elapsed, "words": len(text.split()), "channels": channels,
        "usage": run["usage"], "failure": (run.get("error") or {}).get("code"),
        "models": run.get("providers", []),
        "retrieval": result.get("retrieval", []),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5175")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    args = parser.parse_args()
    with httpx.Client(base_url=f"{args.url.rstrip('/')}/api/v1", timeout=15) as client:
        ready = client.get("/health/ready").raise_for_status().json()["checks"]
        token = client.post("/auth/register", json={
            "email": f"perf-{uuid.uuid4().hex[:12]}@example.test", "password": uuid.uuid4().hex,
            "display_name": "Benchmark DocAgent",
        }).raise_for_status().json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        try:
            rows = []
            for name in args.cases:
                row = benchmark(client, name)
                rows.append(row)
                print(json.dumps(row), flush=True)
        finally:
            client.delete("/auth/me").raise_for_status()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"provider": ready["provider"], "model": ready["model"], "results": rows},
                                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
