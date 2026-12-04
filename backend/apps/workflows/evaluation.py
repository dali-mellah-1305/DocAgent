"""Évaluation de l'assistant sur un corpus fictif annoté (README §27.6).

Chaque dossier du corpus contient un document Markdown et un fichier ``expected.yaml`` qui
décrit des demandes et ce que la réponse doit, ou ne doit pas, contenir. Les demandes passent
par le même chemin que l'assistant (intention, plan, exécution), sans base de données :
rien n'est enregistré, et les opérations qui lisent ou écrivent en base ne sont pas exécutées.
"""

import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median

import yaml
from bson import ObjectId

from ai import config, extraction
from ai.context import RenderedDocument, document_text
from ai.intent import MAX_CALLS, make_plan, normalized, understand
from ai.language import detect_language
from apps.documents import segmentation
from apps.workflows.operations import execute
from apps.workflows.runtime import BudgetedRouter
from config.env import get_env

ROOT = Path(__file__).resolve().parents[2] / "tests" / "ai_eval"
CORPUS = ROOT / "corpus"
REPORTS = ROOT / "reports"
# Lisent ou écrivent en base : seul le plan est évalué.
NOT_EXECUTED = {"version_comparison", "structure_improvement"}
CASE_KEYS = {"id", "prompt", "operation", "clarification", "fields", "include", "include_any", "exclude",
             "min_sources"}


@dataclass
class Case:
    id: str
    prompt: str
    operation: list[str] = field(default_factory=list)
    clarification: bool = False
    fields: list[str] | None = None
    include: list[str] = field(default_factory=list)
    include_any: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    min_sources: int = 0


@dataclass
class Sample:
    name: str
    doc: dict
    rendered: RenderedDocument
    cases: list[Case]


def _strings(value, key: str, where: str) -> list[str]:
    value = [value] if isinstance(value, str) else value
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise ValueError(f"{where} : « {key} » doit être un texte ou une liste de textes.")
    return value


def _case(raw, where: str) -> Case:
    if not isinstance(raw, dict) or not raw.get("id") or not raw.get("prompt"):
        raise ValueError(f"{where} : chaque cas doit avoir un « id » et un « prompt ».")
    if unknown := set(raw) - CASE_KEYS:
        raise ValueError(f"{where} : clé(s) inconnue(s) {sorted(unknown)} dans le cas « {raw['id']} ».")
    where = f"{where}, cas « {raw['id']} »"
    return Case(
        id=str(raw["id"]), prompt=str(raw["prompt"]),
        operation=_strings(raw["operation"], "operation", where) if "operation" in raw else [],
        clarification=bool(raw.get("clarification", False)),
        fields=_strings(raw["fields"], "fields", where) if "fields" in raw else None,
        include=_strings(raw.get("include", []), "include", where),
        include_any=_strings(raw.get("include_any", []), "include_any", where),
        exclude=_strings(raw.get("exclude", []), "exclude", where),
        min_sources=int(raw.get("min_sources", 0)),
    )


def load(corpus: Path = CORPUS, documents: list[str] | None = None,
         cases: list[str] | None = None) -> list[Sample]:
    """Lit le corpus ; ``cases`` accepte « cas » ou « dossier/cas »."""
    samples = []
    for expected in sorted(Path(corpus).glob("*/expected.yaml")):
        name = expected.parent.name
        if documents and name not in documents:
            continue
        spec = yaml.safe_load(expected.read_text(encoding="utf-8")) or {}
        if not spec.get("document") or not isinstance(spec.get("cases"), list):
            raise ValueError(f"{expected} : « document » et « cases » sont obligatoires.")
        selected = [_case(raw, str(expected)) for raw in spec["cases"]]
        if len({case.id for case in selected}) != len(selected):
            raise ValueError(f"{expected} : deux cas portent le même « id ».")
        if cases:
            selected = [case for case in selected if case.id in cases or f"{name}/{case.id}" in cases]
        if not selected:
            continue
        blocks = segmentation.from_markdown((expected.parent / spec["document"]).read_text(encoding="utf-8"))
        language = spec.get("language") or detect_language(document_text(blocks))
        doc = {"_id": ObjectId(), "owner_id": ObjectId(), "title": spec.get("title") or name, "revision": 1,
               "language": language, "template_id": spec.get("template"), "content": {"blocks": blocks}}
        rendered = RenderedDocument(str(doc["_id"]), blocks, language, doc["template_id"])
        samples.append(Sample(name, doc, rendered, selected))
    return samples


def _normalized(text: str) -> str:
    # NFKC ramène les espaces insécables (12 000 €) à une espace ordinaire.
    text = unicodedata.normalize("NFKC", text).replace("’", "'").casefold()
    return re.sub(r"\s+", " ", text)


def _visible(outcomes) -> tuple[str, int]:
    """Texte présenté à l'utilisateur et nombre d'éléments sourcés."""
    parts, sources = [], 0
    for outcome in outcomes:
        if answer := outcome.answer:
            parts.append(answer.get("content") or "")
            sources += len(answer.get("citations") or [])
        if report := outcome.report:
            parts.append(report.get("message") or "")
            for item in report.get("fields", []):
                if item["status"] == "found":
                    parts.append(str(item["value"]))
                    sources += 1
            for item in report.get("items", []):
                parts.append(item.get("text") or "")
                sources += bool(item.get("sources"))
        if summary := outcome.summary:
            for items in summary.values():
                for item in items if isinstance(items, list) else []:
                    if isinstance(item, dict):
                        parts.extend(str(item.get(key) or "") for key in ("text", "owner", "due"))
                        sources += bool(item.get("source_block_ids"))
        for draft in outcome.suggestions:
            parts.extend([draft.get("replacement") or "", draft.get("explanation") or "",
                          *(draft.get("alternatives") or [])])
            sources += 1
    return "\n".join(part for part in parts if part), sources


def _failures(case: Case, plan, text: str, sources: int, fields: list[str] | None) -> list[str]:
    failures = []
    operations = [step.operation for step in plan.steps]
    if bool(plan.clarification) != case.clarification:
        failures.append(f"Précision demandée : « {plan.clarification} »" if plan.clarification
                        else "Une précision était attendue.")
    if case.operation and (not operations or operations[0] not in case.operation):
        failures.append(f"Opération {operations or 'aucune'} au lieu de {case.operation}.")
    if case.fields is not None and fields is not None and set(fields) != set(case.fields):
        failures.append(f"Champs {fields} au lieu de {case.fields}.")
    if case.clarification:
        return failures
    content = _normalized(text)
    failures += [f"Absent de la réponse : « {item} »." for item in case.include if _normalized(item) not in content]
    if case.include_any and not any(_normalized(item) in content for item in case.include_any):
        failures.append(f"Aucun de : {case.include_any}.")
    failures += [f"Présent dans la réponse : « {item} »." for item in case.exclude if _normalized(item) in content]
    if sources < case.min_sources:
        failures.append(f"{sources} élément(s) sourcé(s) au lieu d'au moins {case.min_sources}.")
    return failures


def run_case(router, sample: Sample, case: Case) -> dict:
    started = time.monotonic()
    budgeted = BudgetedRouter(router, MAX_CALLS + 1)
    records, outcomes, plan, fields = [], [], None, None
    result = {"id": f"{sample.name}/{case.id}", "prompt": case.prompt}
    try:
        intent, records = understand(budgeted, case.prompt, sample.rendered, None, None, False)
        plan = make_plan(intent, sample.rendered, case.prompt, None, None, get_env().max_analysis_words)
        for step in plan.steps:
            if step.operation == "extraction":
                # Champs demandés à l'agent, même quand aucune valeur n'est trouvée.
                schema = extraction.for_request(sample.doc["template_id"], normalized(case.prompt))
                fields = list(schema["properties"])
            if step.operation in NOT_EXECUTED:
                continue
            outcome = execute(budgeted, sample.doc, step, case.prompt, [], None, plan.detail, [])
            records.extend(outcome.records)
            outcomes.append(outcome)
    # Une évaluation va au bout du corpus : l'erreur d'un cas est consignée dans le rapport.
    except Exception as exc:  # noqa: BLE001
        records.extend(getattr(exc, "traces", []))
        result.update(status="error", failures=[f"Erreur {getattr(exc, 'code', type(exc).__name__)} : {exc}"])
    text, sources = _visible(outcomes)
    if "status" not in result:
        failures = _failures(case, plan, text, sources, fields)
        result.update(status="failed" if failures else "passed", failures=failures)
    result.update(
        plan=[{"operation": step.operation, "scope": step.scope} for step in plan.steps] if plan else [],
        clarification=plan.clarification if plan else None, fields=fields, sources=sources,
        output=text[:4000], duration_ms=round((time.monotonic() - started) * 1000),
        agents=[{key: record.get(key) for key in ("agent", "provider", "model", "status", "attempts", "error_code")}
                | {"latency_ms": record["usage"]["latency_ms"], "input_tokens": record["usage"]["input_tokens"],
                   "output_tokens": record["usage"]["output_tokens"],
                   "drop_reasons": record["output_summary"]["drop_reasons"]} for record in records],
    )
    return result


def _percentile(values: list[int], share: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


def totals(results: list[dict]) -> dict:
    agents = [agent for result in results for agent in result["agents"]]
    drops: dict[str, int] = {}
    for agent in agents:
        for reason, count in (agent["drop_reasons"] or {}).items():
            drops[reason] = drops.get(reason, 0) + count
    durations = [result["duration_ms"] for result in results]
    passed = sum(result["status"] == "passed" for result in results)
    return {
        "cases": len(results), "passed": passed,
        "failed": sum(result["status"] == "failed" for result in results),
        "errors": sum(result["status"] == "error" for result in results),
        "pass_rate": round(passed / len(results), 3) if results else 0,
        "agent_calls": len(agents),
        "valid_first_try": round(sum(a["status"] == "completed" and a["attempts"] == 1 for a in agents) / len(agents), 3)
        if agents else None,
        "duration_ms": {"p50": round(median(durations)) if durations else 0, "p95": _percentile(durations, 0.95)},
        "input_tokens": sum(agent["input_tokens"] for agent in agents),
        "output_tokens": sum(agent["output_tokens"] for agent in agents),
        "drop_reasons": dict(sorted(drops.items(), key=lambda item: -item[1])),
    }


def _previous(reports: Path, provider: str) -> dict | None:
    for path in sorted(reports.glob(f"*-{provider}.json"), reverse=True):
        try:
            return json.loads(path.read_text(encoding="utf-8")) | {"file": path.name}
        except (OSError, ValueError):
            continue
    return None


def compare(previous: dict | None, results: list[dict]) -> dict | None:
    if not previous:
        return None
    before = {case["id"]: case["status"] for case in previous.get("cases", [])}
    common = [result for result in results if result["id"] in before]
    return {
        "file": previous["file"],
        "regressions": [r["id"] for r in common if before[r["id"]] == "passed" and r["status"] != "passed"],
        "fixed": [r["id"] for r in common if before[r["id"]] != "passed" and r["status"] == "passed"],
    }


def markdown(report: dict) -> str:
    summary = report["totals"]
    lines = [
        f"# Évaluation de l'assistant — {report['started_at']}", "",
        f"Fournisseur : {report['provider']} ({', '.join(report['models']) or 'aucun appel'})", "",
        f"**{summary['passed']} / {summary['cases']} cas réussis** ({summary['failed']} en échec, "
        f"{summary['errors']} en erreur). Appels d'agents : {summary['agent_calls']}, valides au premier essai : "
        f"{summary['valid_first_try']}. Durée par cas : p50 {summary['duration_ms']['p50']} ms, "
        f"p95 {summary['duration_ms']['p95']} ms. Jetons : {summary['input_tokens']} en entrée, "
        f"{summary['output_tokens']} en sortie.", "",
    ]
    if comparison := report["comparison"]:
        lines += [f"Comparé à {comparison['file']} : régressions {comparison['regressions'] or 'aucune'}, "
                  f"corrigés {comparison['fixed'] or 'aucun'}.", ""]
    if summary["drop_reasons"]:
        lines += ["Suppressions par la vérification : "
                  + ", ".join(f"{reason} {count}" for reason, count in summary["drop_reasons"].items()), ""]
    lines += ["| Cas | Résultat | Plan | Durée | Écarts |", "|---|---|---|---|---|"]
    mark = {"passed": "réussi", "failed": "échec", "error": "erreur"}
    for case in report["cases"]:
        plan = ", ".join(step["operation"] for step in case["plan"]) or "—"
        failures = "<br>".join(item.replace("|", "\\|") for item in case["failures"]) or ""
        lines.append(f"| {case['id']} | {mark[case['status']]} | {plan} | {case['duration_ms']} ms | {failures} |")
    lines += ["", f"Versions des prompts : {json.dumps(report['prompt_versions'], ensure_ascii=False)}", ""]
    return "\n".join(lines)


def evaluate(router, samples: list[Sample], reports: Path = REPORTS, on_case=None) -> tuple[dict, Path]:
    started = datetime.now()
    provider = get_env().llm_provider
    results = []
    for sample in samples:
        for case in sample.cases:
            results.append(run_case(router, sample, case))
            if on_case:
                on_case(results[-1])
    reports.mkdir(parents=True, exist_ok=True)
    report = {
        "started_at": started.isoformat(timespec="seconds"), "provider": provider,
        "models": sorted({agent["model"] for r in results for agent in r["agents"] if agent["model"]}),
        "prompt_versions": config.PROMPT_VERSION, "totals": totals(results),
        "comparison": compare(_previous(reports, provider), results), "cases": results,
    }
    path = reports / f"{started:%Y%m%d-%H%M%S}-{provider}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    path.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    return report, path
