"""Prépare un corpus Gemini et évalue l’extraction de certifications dans DocAgent."""

import argparse
import json
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "docs" / "performance" / "certifications-tuning"


@dataclass(frozen=True)
class Example:
    name: str
    prompt: str
    document: str
    expected: tuple[str, ...]


TEST = (
    Example("rubrique", "Extrais seulement les certifications dans ce texte.",
            "# Profil Atlas\n\nContact : profil@example.test\n\n## Certifications\n\n- ÉcoAudit Niveau 2 (Institut Atlas)"
            "\n- Cartographie Numérique (Campus Orion)\n\n## Compétences\n\nQGIS, Python.",
            ("ÉcoAudit Niveau 2 (Institut Atlas)", "Cartographie Numérique (Campus Orion)")),
    Example("ligne", "Extracter seulement certifications dans ce texte", "# Profil Béryl\n\n"
            "Certifications — Design Système (École Béryl), Test Logiciel Niveau 1 (Alto).",
            ("Design Système (École Béryl)", "Test Logiciel Niveau 1 (Alto)")),
    Example("prose", "Extrais les certificats obtenus.",
            "J’ai obtenu le certificat Gestion de Crise (Institut Nord) après mes études.\n\nCompétences : analyse, suivi.",
            ("Gestion de Crise (Institut Nord)",)),
    Example("absence", "Extrais seulement les certifications.",
            "# Profil Cobalt\n\nContact : cobalt@example.test\n\nLicence de sociologie, maîtrise de Java.", ()),
    Example("en_cours", "Extrais uniquement les certifications.",
            "La certification Cyber Défense Horizon est en préparation.\n\nJ’ai suivi une formation interne courte.", ()),
    Example("anglais", "Extract only the certifications.",
            "# Profile Delta\n\nPhone: 01 02 03 04 05\n\n## Certifications\n\n- Coastal Risk Practitioner (Delta School)",
            ("Coastal Risk Practitioner (Delta School)",)),
    Example("noms", "Extrais uniquement les noms des certifications, sans les noms ni les coordonnées.",
            "# Profil Hélios\n\nContact : helios@example.test\n\n## Certifications\n\n- Logistique Durable (École Hélios)",
            ("Logistique Durable (École Hélios)",)),
    Example("separation", "Extrais les certifications, sans les compétences.",
            "Certifications : Archivage Électronique (Académie Jade).\n\nCompétences : Python, Git.",
            ("Archivage Électronique (Académie Jade)",)),
)


def training_examples():
    topics = ("Accessibilité", "Archivistique", "Qualité logicielle", "Énergie", "Analyse financière", "Rédaction technique",
              "Systèmes embarqués", "Design industriel", "Sécurité cloud", "Audit", "Urbanisme", "Visualisation de données",
              "Cartographie", "Mécatronique", "Pédagogie", "Métrologie", "Communication", "Logistique", "Statistiques", "Son")
    for number, topic in enumerate(topics, 1):
        first = f"Pratique {topic} (Centre Étude {number})"
        second = f"Fondamentaux {topic} (Institut Exemple {number})"
        contact = f"# Profil synthétique {number}\n\nContact : profil{number}@example.test\n\n"
        yield Example(f"{number}-rubrique", "Extrais les certifications.",
                      contact + f"## Certifications\n\n- {first}\n- {second}\n\n## Compétences\n\nPlanification.",
                      (first, second))
        yield Example(f"{number}-liste", "Extracter seulement certifications dans ce texte",
                      contact + f"Certifications — {first}, {second}.\n\nLangues : français, anglais.", (first, second))
        yield Example(f"{number}-obtenu", "Donne-moi uniquement les certificats obtenus.",
                      contact + f"## Formation continue\n\nJ’ai obtenu le certificat {first}. {second} est en préparation.", (first,))
        yield Example(f"{number}-attendu", "Extrais les certifications acquises.",
                      contact + f"Objectif l’an prochain : préparer la certification {first}.", ())
        yield Example(f"{number}-aucune", "Extrais seulement les certifications.",
                      contact + f"## Formation\n\nInitiation en {topic}, atelier sans certificat.", ())


def prepare(output: Path):
    sys.path.insert(0, str(ROOT / "backend"))
    from ai.agents.base import CANARY
    from ai.context import RenderedDocument, block_text
    from ai.extraction import extract, for_request
    from ai.intent import normalized
    from ai.providers.base import LLMResult
    from apps.documents.segmentation import from_markdown

    class Recorder:
        name = model = "corpus-local"

        def __init__(self, output_text):
            self.output_text = output_text

        def generate_structured(self, request, schema):
            self.record = {
                "systemInstruction": {"parts": [{"text": request.system.replace(CANARY, "EXEMPLE_SYNTHETIQUE")}]},
                "contents": [{"role": "user", "parts": [{"text": request.messages[-1]["content"]}]},
                             {"role": "model", "parts": [{"text": self.output_text}]}],
            }
            return LLMResult(schema.model_validate_json(self.output_text), self.output_text)

    output.mkdir(parents=True, exist_ok=True)
    for name, examples in (("train", list(training_examples())), ("test", TEST)):
        with (output / f"{name}.jsonl").open("w", encoding="utf-8", newline="\n") as file:
            for example in examples:
                blocks = from_markdown(example.document)
                for index, block in enumerate(blocks, 1):
                    block["id"] = f"b_{index:08x}"
                doc = RenderedDocument(example.name, blocks, template_id="descriptive_sheet")
                fields = [{"path": f"certifications[{index}]", "status": "found", "source": {
                    "block_id": next(block["id"] for block in blocks if value in block_text(block)), "quote": value,
                }} for index, value in enumerate(example.expected)]
                recorder = Recorder(json.dumps({"fields": fields}, ensure_ascii=False))
                schema = for_request(doc.template_id, normalized(example.prompt))
                result, _ = extract(recorder, doc, schema, focus=example.prompt)
                if result["data"] != {"certifications": list(example.expected)}:
                    raise ValueError(f"Exemple incompatible avec la validation de DocAgent: {example.name}")
                file.write(json.dumps(recorder.record, ensure_ascii=False) + "\n")
        print(f"{name}: {len(examples)} exemples validés")


def evaluate_case(client: httpx.Client, example: Example) -> dict:
    doc = client.post("/documents", json={"title": example.name, "content": example.document,
        "format": "markdown", "template_id": "descriptive_sheet"}).raise_for_status().json()
    job = client.post(f"/documents/{doc['id']}/workflows", json={"prompt": example.prompt}).raise_for_status().json()
    deadline = time.monotonic() + 105
    url = f"/analyses/{job['run_id']}"
    while True:
        run = client.get(url).raise_for_status().json()
        if run["status"] not in {"queued", "running"} or time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    reports = (run.get("result") or {}).get("reports", [])
    fields = [item for report in reports for item in report.get("fields", []) if item["status"] == "found"]
    blocks = {item["id"]: item.get("text", "") for item in doc["blocks"]}
    anchored = all(item.get("source") and item["source"]["quote"] == item["value"]
                   and item["value"] in blocks.get(item["source"]["block_id"], "") for item in fields)
    correct_scope = all(item["path"].startswith("certifications[") for item in fields)
    predicted = [item["value"] for item in fields]
    exact = sorted(predicted) == sorted(example.expected)
    return {"case": example.name, "success": run["status"] == "completed" and bool(reports) and exact and anchored and correct_scope,
            "status": run["status"], "expected": list(example.expected), "returned": predicted,
            "correct_scope": correct_scope, "citations_verified": anchored, "llm_calls": run["usage"]["llm_calls"]}


def evaluate(output: Path, url: str):
    with httpx.Client(base_url=f"{url.rstrip('/')}/api/v1", timeout=15) as client:
        checks = client.get("/health/ready").raise_for_status().json()["checks"]
        account = client.post("/auth/register", json={"email": f"cert-eval-{uuid.uuid4().hex[:12]}@example.test",
            "password": uuid.uuid4().hex, "display_name": "Évaluation certifications"}).raise_for_status().json()
        client.headers["Authorization"] = "Bearer " + account["access_token"]
        try:
            cases = []
            for example in TEST:
                result = evaluate_case(client, example)
                cases.append(result)
                print(json.dumps(result, ensure_ascii=True), flush=True)
        finally:
            client.delete("/auth/me").raise_for_status()
    output.mkdir(parents=True, exist_ok=True)
    summary = {"provider": checks.get("provider"), "model": checks.get("model"),
               "passed": sum(case["success"] for case in cases), "total": len(cases), "cases": cases}
    (output / "baseline.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "evaluate"))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--url", default="http://127.0.0.1:5175")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.output)
    else:
        evaluate(args.output, args.url)
