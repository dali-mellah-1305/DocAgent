"""Adaptation des agents existants aux portées calculées par le plan."""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from ai import config, extraction, orchestrator
from ai.agents.base import run_agent, trace
from ai.context import RenderedDocument, block_text, escape
from ai.drafts import Verifier, from_writing
from ai.intent import REWRITE, Step, normalized
from ai.orchestrator import AgentFailure
from ai.retrieval import MIN_DOCUMENT_WORDS, SCOPED_CONTEXT_WORDS, Source, as_document, lead, search
from ai.schemas import GenerationOutput, WritingOutput
from ai.verification.entities import hard_entities
from apps.analysis import runner
from apps.documents import service as documents
from core.mongo import get_db

WRITING_CATEGORIES = {
    "correction": {"spelling", "grammar", "punctuation"},
    "repetition_removal": {"repetition"},
    "error_explanation": {"spelling", "grammar", "punctuation", "repetition", "ambiguity", "clarity"},
}
REWRITE_ACTIONS = {
    "tone_rewrite": "formal", "rephrasing": "rephrase", "shortening": "shorten",
    "accessibility_rewrite": "plain_language",
}
REVIEW_AGENTS = {
    "consistency_check": {"coherence"}, "completeness_check": {"completeness"},
    "full_review": {"writing", "coherence", "completeness"},
}


@dataclass
class Outcome:
    suggestions: list = field(default_factory=list)
    records: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    report: dict | None = None
    summary: dict | None = None
    answer: dict | None = None
    proposal_version_id: object = None
    retrieval: dict | None = None


def _offset(suggestions, step: Step):
    if step.selection:
        for draft in suggestions:
            for anchor in draft["anchors"]:
                anchor["start"] += step.selection["start"]
                anchor["end"] += step.selection["start"]
    return suggestions


def _report(step: Step, drafts: list[dict]) -> dict:
    return {"title": step.label, "items": [
        {"category": draft["category"], "severity": draft["severity"], "text": draft["explanation"],
         "sources": [{"block_id": item["block_id"], "quote": item["quote"]} for item in draft["anchors"]]}
        for draft in drafts
    ]}


def _writing(router, rendered, step):
    agent = run_agent(router, "writing", "Agent de correction", ["writing", "workflow_writing"], rendered.render(),
                      WritingOutput, doc_language=rendered.language,
                      values={"max_suggestions": 50, "allowed_categories": ", ".join(sorted(WRITING_CATEGORIES[step.operation]))},
                      timeout_s=config.SYNC_TIMEOUT_S)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])
    verifier = Verifier(rendered.blocks, rendered.language)
    allowed = WRITING_CATEGORIES[step.operation]
    candidates = [item for item in agent.output.suggestions if item.category in allowed]
    drafts = from_writing(candidates, verifier)
    record = trace(agent, len(drafts), {**verifier.dropped, "category_not_allowed": len(agent.output.suggestions) - len(candidates)})
    if step.operation == "error_explanation":
        return Outcome(report=_report(step, drafts), records=[record])
    return Outcome(suggestions=_offset(drafts, step), records=[record])


def _rewrite(router, rendered, step):
    outcome = Outcome()
    action = REWRITE_ACTIONS[step.operation]
    if step.operation == "tone_rewrite" and step.params.tone not in (None, "formal", "professional"):
        action = "custom"
    if step.operation == "shortening" and step.params.length_words:
        action = "custom"
    for block in rendered.blocks:
        quote = block_text(block)
        if not quote.strip() or block["type"] in ("table", "code"):
            continue
        instruction = ""
        if action == "custom":
            instruction = (f"Adopte un ton {step.params.tone}." if step.operation == "tone_rewrite"
                           else f"Raccourcis le passage à environ {step.params.length_words} mots.")
        draft, _, record = orchestrator.targeted_action(
            router, rendered, {"block_id": block["id"], "start": 0, "end": len(quote), "quote": quote},
            action, instruction,
        )
        outcome.records.append(record)
        if draft:
            outcome.suggestions.append(draft)
    _offset(outcome.suggestions, step)
    return outcome


def _compare(doc: dict, step: Step) -> Outcome:
    oldest = step.params.version_ref == "first"
    previous = get_db().document_versions.find_one(
        {"document_id": doc["_id"], "owner_id": doc["owner_id"], "kind": "snapshot",
         "revision_at_snapshot": {"$lt": doc["revision"]}},
        sort=[("number", 1 if oldest else -1)],
    )
    if not previous:
        return Outcome(report={"title": step.label, "items": [], "message": "Aucune version antérieure à comparer."})
    before = previous["blocks"]
    after = documents.blocks_of(doc)
    changes = SequenceMatcher(None, [block_text(b) for b in before], [block_text(b) for b in after], autojunk=False)
    items = []
    labels = {"insert": "Ajout", "delete": "Suppression", "replace": "Remplacement"}
    for operation, left, left_end, right, right_end in changes.get_opcodes():
        if operation == "equal":
            continue
        prior = "\n".join(block_text(b) for b in before[left:left_end])
        current = "\n".join(block_text(b) for b in after[right:right_end])
        items.append({"text": labels[operation], "before": prior[:1000], "after": current[:1000],
                      "sources": [{"block_id": b["id"], "quote": block_text(b)[:220]} for b in after[right:right_end][:3]]})
    return Outcome(report={"title": f"{step.label} · v{previous['number']}", "items": items[:40]})


def source_for(doc: dict, blocks: list[dict] | None = None) -> Source:
    return Source(str(doc["_id"]), doc["title"], doc["revision"],
                  blocks if blocks is not None else documents.blocks_of(doc))


def _answer(router, source: Source, rendered: RenderedDocument, step: Step, prompt: str,
            history: list[dict], references: list[Source]) -> Outcome:
    comparison = step.operation == "reference_verification"
    if comparison and not references:
        return Outcome(report={"title": step.label, "items": [],
                               "message": "Ajoutez les documents de référence à la demande pour les comparer."})
    context_history = [{**item, "content": item["content"][:550]} for item in history[-4:]]
    retrieval = None
    matched = {}
    labels = None
    # Des sections choisies explicitement sont lues en entier : la demande peut les recouper toutes.
    whole_scope = step.narrowed and rendered.words <= SCOPED_CONTEXT_WORDS
    if not step.selection and (references or (rendered.words >= MIN_DOCUMENT_WORDS and not whole_scope)):
        query = prompt
        if len(prompt.split()) <= 12 and normalized(prompt).startswith(("et ", "and ", "sa ", "son ", "ses ")):
            previous = next((item["content"] for item in reversed(context_history) if item["role"] == "user"), "")
            query = f"{previous} {prompt}"
        matches = search([source, *references], query, require_sources=comparison)
        fallback = not matches and not comparison
        if fallback:
            # Aucun mot partagé (paraphrase, autre langue) : le début du document porte en général le sujet,
            # le résumé et l'objectif. Les citations restent vérifiées sur ces passages.
            matches = lead(source)
        retrieval = {"input_words": rendered.words + sum(RenderedDocument(s.document_id, s.blocks).words for s in references),
                     "passages": len(matches), "context_words": sum(match.word_count for match in matches),
                     **({"fallback": "lead"} if fallback else {})}
        covered = {item.source.document_id for item in matches}
        if not matches or (comparison and covered != {item.document_id for item in (source, *references)}):
            message = "Les passages retrouvés ne suffisent pas pour répondre avec une source. Précisez le titre, le nom ou le passage recherché."
            if comparison:
                return Outcome(report={"title": step.label, "items": [], "message": message}, retrieval=retrieval)
            return Outcome(answer={"content": message, "citations": []}, retrieval=retrieval)
        rendered, matched = as_document(rendered, matches)
        if references:
            labels = [{"block_id": key, "document": match.source.title, "section": match.section}
                      for key, match in matched.items()]
    selection = ({**step.selection, "start": 0, "end": len(step.selection["quote"])}
                 if step.selection else None)
    answer, _, record = orchestrator.chat(router, rendered, context_history, prompt, selection, sources=labels)
    citations = answer["citations"]
    if matched:
        citations = [matched[item["block_id"]].citation(item["quote"], source.document_id)
                     for item in citations if item["block_id"] in matched]
    content = answer["content"]
    if retrieval and not citations:
        content = "Les extraits consultés ne permettent pas de donner une réponse vérifiable."
    if comparison:
        cited = {item.get("document_id", source.document_id) for item in citations}
        if cited != {item.document_id for item in (source, *references)}:
            return Outcome(report={"title": step.label, "items": [],
                                   "message": "Les sources vérifiées ne suffisent pas pour comparer tous les documents."},
                           records=[record], retrieval=retrieval)
        return Outcome(report={"title": step.label, "items": [{"text": content, "sources": citations}]},
                       records=[record], retrieval=retrieval)
    return Outcome(answer={"content": content, "citations": citations}, records=[record], retrieval=retrieval)


_PLACEHOLDER = re.compile(r"\[À COMPLÉTER[^\]]*\]")
_LANGUAGES = (("anglais", r"\ben anglais\b|\bin english\b"), ("français", r"\ben francais\b|\bin french\b"),
              ("espagnol", r"\ben espagnol\b|\bin spanish\b"), ("allemand", r"\ben allemand\b|\bin german\b"),
              ("arabe", r"\ben arabe\b|\bin arabic\b"))


def output_language(prompt: str) -> str:
    """Langue demandée explicitement, sinon celle de la demande (français ou anglais)."""
    text = normalized(prompt)
    for language, pattern in _LANGUAGES:
        if re.search(pattern, text):
            return language
    french = len(re.findall(r"\b(?:le|la|les|de|des|du|un|une|en|et|mon|ma|mes|tu|peux|fais|redige|ecris|"
                            r"lettre|pour|sur|avec|moi|transforme\w*)\b", text))
    english = len(re.findall(r"\b(?:the|a|an|my|of|for|with|write|draft|make|please|cover|letter|into|from|turn)\b",
                             text))
    return "anglais" if english > french else "français"


def _generate(router, rendered: RenderedDocument, step: Step, prompt: str) -> Outcome:
    """Nouveau texte (lettre, e-mail, post…) fondé sur le document, rendu dans la conversation."""
    context, matched = rendered, {}
    if rendered.words > SCOPED_CONTEXT_WORDS:
        source = Source(rendered.id, "", 0, rendered.blocks)
        context, matched = as_document(rendered, search([source], prompt) or lead(source))
    agent = run_agent(router, "generation", "Agent de rédaction", ["generation"],
                      f"{context.render()}\n<request>{escape(prompt[:1500])}</request>\n"
                      f"<output_language>{output_language(prompt)}</output_language>", GenerationOutput,
                      doc_language=rendered.language, timeout_s=config.SYNC_TIMEOUT_S)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])
    output = agent.output
    verifier = Verifier(context.blocks, context.language)
    citations = []
    for fact in output.facts:
        anchor = verifier.anchor(fact.block_id, fact.quote, unique=False, editable=False)
        if not anchor:
            verifier.drop("citation_not_found")
        elif matched:
            citations.append(matched[anchor["block_id"]].citation(anchor["quote"], rendered.id))
        else:
            citations.append({"block_id": anchor["block_id"], "quote": anchor["quote"]})
    text = output.content.strip()
    # Chiffres, montants, e-mails et URL absents du document et de la demande : signalés, jamais masqués.
    allowed = "\n".join(block_text(block) for block in context.blocks) + "\n" + prompt
    unknown = sorted(item.split(":", 1)[1] for item in hard_entities(_PLACEHOLDER.sub("", text)) - hard_entities(allowed)
                     if not item.startswith("date:"))
    notes = []
    if output.missing:
        notes.append("À compléter : " + " ; ".join(output.missing) + ".")
    if unknown:
        notes.append("À vérifier, absent du document : " + ", ".join(unknown) + ".")
    content = "\n\n".join([output.title.strip(), text, *notes]) if output.title.strip() else "\n\n".join([text, *notes])
    record = trace(agent, len(citations), {**verifier.dropped, **({"unverified_values": len(unknown)} if unknown else {})})
    return Outcome(answer={"content": content, "citations": citations}, records=[record])


def execute(router, doc: dict, step: Step, prompt: str, history: list[dict], run_id, detail: str,
            references: list[Source] | None = None):
    rendered = RenderedDocument(str(doc["_id"]), step.blocks, doc.get("language") or "fr", doc.get("template_id"))
    operation = step.operation
    if operation in WRITING_CATEGORIES:
        return _writing(router, rendered, step)
    if operation in REWRITE:
        return _rewrite(router, rendered, step)
    if operation in REVIEW_AGENTS:
        review = orchestrator.full_analysis(router, rendered, agents=REVIEW_AGENTS[operation])
        if review.status == "failed":
            raise AgentFailure(review.error_code or "LLM_PROVIDER_ERROR", review.traces)
        family = {"consistency_check": "coherence", "completeness_check": "missing"}.get(operation)
        drafts = [draft for draft in review.suggestions if not family or draft["family"] == family]
        warnings = review.warnings
        if review.status == "partial":
            warnings = [*warnings, {"code": "ANALYSIS_PARTIAL", "message": "Certains agents n’ont pas répondu."}]
        return Outcome(report=_report(step, drafts), records=review.traces, warnings=warnings)
    if operation == "summarization":
        summary, dropped, record = orchestrator.summarize(
            router, rendered, [], detail=detail, length_words=step.params.length_words,
            length_paragraphs=step.params.length_paragraphs,
        )
        warnings = [{"code": "SUMMARY_UNSOURCED", "message": f"{dropped} élément(s) sans source vérifiée."}] if dropped else []
        return Outcome(summary=summary, records=[record], warnings=warnings)
    if operation == "version_comparison":
        return _compare(doc, step)
    if operation == "structure_improvement":
        version, records = runner.build_proposal(doc, doc.get("template_id") or "free_text", run_id)
        return Outcome(proposal_version_id=version["_id"], records=records)
    if operation == "extraction":
        schema = extraction.for_request(doc.get("template_id"), normalized(prompt))
        extracted, record = extraction.extract(router, rendered, schema, focus=prompt)
        fields = extracted["fields"]
        message = None
        if not any(item["status"] == "found" for item in fields):
            message = ("Aucune certification vérifiable n’a été trouvée dans le texte."
                       if schema["properties"].keys() == {"certifications"}
                       else "Aucune valeur vérifiable n’a été trouvée pour cette demande.")
        return Outcome(report={"title": step.label, "fields": fields, "items": [], "message": message}, records=[record])
    if operation == "content_generation":
        return _generate(router, rendered, step, prompt)
    if operation in {"question_answering", "reference_verification"}:
        return _answer(router, source_for(doc, step.blocks), rendered, step, prompt, history, references or [])
    raise RuntimeError(f"Opération non implémentée : {operation}")
