"""Orchestration déterministe des agents (README §17). La couche ai/ ne connaît ni HTTP ni MongoDB."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field

from ai import config, drafts
from ai.agents.base import AgentResult, run_agent, trace
from ai.consolidation import consolidate
from ai.context import RenderedDocument, block_text, escape, render_blocks, segments
from ai.language import detect_language
from ai.schemas import (
    ActionOutput,
    AnalyzerOutput,
    AssistantOutput,
    CoherenceOutput,
    CompletenessOutput,
    StructureOutput,
    SummaryOutput,
    WritingOutput,
)
from ai.templates_loader import get_template, load_templates
from ai.verification import anchors as anchoring
from ai.verification import candidates, coverage, entities, injection

PLACEHOLDER = re.compile(r"\[(?:À COMPLÉTER|À ARBITRER) : [^\]]+\]")


class AgentFailure(Exception):
    def __init__(self, code: str, traces: list):
        super().__init__(code)
        self.code = code
        self.traces = traces


@dataclass
class AnalysisResult:
    status: str
    suggestions: list = field(default_factory=list)
    traces: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    dropped: dict = field(default_factory=dict)
    template_id: str = "free_text"
    language: str = "fr"
    document_profile: dict | None = None
    checklist: list | None = None
    error_code: str | None = None


def _timed(future, deadline: float, agent: str) -> AgentResult:
    try:
        return future.result(timeout=max(0.0, deadline - time.monotonic()))
    except FutureTimeout:
        return AgentResult(agent, "failed", error_code="LLM_TIMEOUT", effort=config.EFFORT[agent])


# --- Analyse complète -------------------------------------------------------
def full_analysis(router, doc: RenderedDocument, *, template_id: str | None = None,
                  agents: set[str] | None = None, rejected: set[str] | None = None, on_step=None) -> AnalysisResult:
    agents = agents if agents is not None else {"writing", "coherence", "completeness"}
    step = on_step or (lambda *a, **k: None)
    deadline = time.monotonic() + config.RUN_TIMEOUT_S
    result = AnalysisResult("failed", language=doc.language)

    step("prepare", "running")
    suspicious = injection.suspicious_blocks(doc.blocks)
    for block_id in suspicious:
        result.warnings.append({"code": "PROMPT_INJECTION_SUSPECTED", "block_id": block_id,
                                "message": "Ce passage ressemble à une instruction adressée à l'IA. "
                                           "Il a été traité comme du contenu."})
    verifier = drafts.Verifier(doc.blocks, doc.language)
    step("prepare", "completed")

    pool = ThreadPoolExecutor(max_workers=6)
    try:
        template_ids = ", ".join(load_templates())
        step("analyzer", "running")
        analyzer_future = pool.submit(
            run_agent, router, "analyzer", "Document Analyzer", ["analyzer"], doc.render(), AnalyzerOutput,
            doc_language=doc.language, values={"template_ids": template_ids})
        writing_futures = []
        if "writing" in agents:
            step("writing", "running")
            for previous, chunk in segments(doc.blocks, config.WRITING_SEGMENT_WORDS):
                content = doc.render(chunk)
                if previous:
                    content = f"<context_before>\n{render_blocks([previous])}\n</context_before>\n{content}"
                writing_futures.append(pool.submit(
                    run_agent, router, "writing", "Writing Agent", ["writing"], content, WritingOutput,
                    doc_language=doc.language, values={"max_suggestions": 60}))
        else:
            step("writing", "skipped")

        analyzer = _timed(analyzer_future, deadline, "analyzer")
        step("analyzer", analyzer.status, analyzer.error_code)
        writings = [_timed(f, deadline, "writing") for f in writing_futures]
        if writings:
            failed = next((w for w in writings if not w.ok), None)
            step("writing", "completed" if any(w.ok for w in writings) else "failed",
                 failed.error_code if failed else None)

        analysis = analyzer.output if analyzer.ok else None
        if analysis:
            result.language = analysis.language if analysis.language in ("fr", "en") else doc.language
            result.document_profile = {"type": analysis.document_type.value,
                                       "confidence": analysis.document_type.confidence,
                                       "language": result.language, "purpose": analysis.purpose}
        chosen = template_id or (analysis.document_type.value if analysis else None)
        template = get_template(chosen) or get_template("free_text")
        result.template_id = template.id

        facts = []
        if analysis:
            facts = [f.model_dump() for f in analysis.facts
                     if verifier.anchor(f.block_id, f.quote, unique=False, editable=False)]
        found_candidates = candidates.contradiction_candidates(facts)

        coherence_future = completeness_future = None
        facts_xml = f"<facts>\n{escape(json.dumps(facts, ensure_ascii=False))}\n</facts>"
        if "coherence" in agents:
            step("coherence", "running")
            content = (f"{doc.render()}\n{facts_xml}\n<candidates>\n"
                       f"{escape(json.dumps(found_candidates, ensure_ascii=False))}\n</candidates>")
            coherence_future = pool.submit(
                run_agent, router, "coherence", "Coherence Agent", ["coherence"], content, CoherenceOutput,
                doc_language=result.language)
        else:
            step("coherence", "skipped")
        if "completeness" in agents and template.checklist:
            step("completeness", "running")
            checklist = json.dumps([{"item_id": c["id"], "label": c["label"], "severity": c["severity"],
                                     "answer_type": c["answer_type"]} for c in template.checklist],
                                   ensure_ascii=False)
            content = (f"{doc.render()}\ndocument_type: {template.id}\n<checklist>\n{checklist}\n</checklist>\n"
                       f"{facts_xml}")
            completeness_future = pool.submit(
                run_agent, router, "completeness", "Completeness Agent", ["completeness"], content,
                CompletenessOutput, doc_language=result.language, values={"template_name": template.name})
        else:
            step("completeness", "skipped")

        coherence = _timed(coherence_future, deadline, "coherence") if coherence_future else None
        if coherence:
            step("coherence", coherence.status, coherence.error_code)
        completeness = _timed(completeness_future, deadline, "completeness") if completeness_future else None
        if completeness:
            step("completeness", completeness.status, completeness.error_code)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    step("verify", "running")
    all_drafts: list = []

    def collect(agent_result: AgentResult, builder):
        before = verifier.dropped.copy()
        built = builder(agent_result.output) if agent_result.ok else []
        all_drafts.extend(built)
        result.traces.append(trace(agent_result, len(built), dict(verifier.dropped - before)))
        result.warnings.extend(agent_result.warnings)

    collect(analyzer, lambda o: drafts.from_analyzer(o, verifier))
    for writing in writings:
        collect(writing, lambda o: drafts.from_writing(o.suggestions, verifier))
    if coherence:
        collect(coherence, lambda o: drafts.from_coherence(o, verifier))
    if completeness:
        collect(completeness, lambda o: drafts.from_completeness(o, verifier))
        if completeness.ok:
            known = {c["id"]: c for c in template.checklist}
            statuses = {s.item_id: s.status for s in completeness.output.checklist if s.item_id in known}
            result.checklist = [{"id": cid, "label": c["label"], "status": statuses.get(cid, "missing")}
                                for cid, c in known.items()]

    dropped = dict(verifier.dropped)
    result.suggestions = consolidate(all_drafts, rejected or set(), verifier.order, dropped)
    result.dropped = dropped
    step("verify", "completed")

    ran = [analyzer, *writings, *[r for r in (coherence, completeness) if r]]
    core_ok = analyzer.ok or any(w.ok for w in writings)
    if all(r.ok for r in ran):
        result.status = "completed"
    elif core_ok:
        result.status = "partial"
    else:
        result.status = "failed"
        result.error_code = next((r.error_code for r in ran if r.error_code), "LLM_PROVIDER_ERROR")
    return result


# --- Action ciblée ------------------------------------------------------------
ACTIONS = {
    "correct": ("Corriger", "corrige uniquement l'orthographe, la grammaire et la ponctuation", "grammar"),
    "rephrase": ("Reformuler", "reformule sans changer le sens", "style"),
    "simplify": ("Simplifier", "simplify", "simplification"),
    "plain_language": ("Langage clair", "plain_language", "simplification"),
    "shorten": ("Raccourcir", "shorten", "clarity"),
    "formal": ("Ton plus formel", "formal", "tone"),
    "explain": ("Expliquer", "explain", "clarity"),
    "custom": ("Consigne libre", "custom", "style"),
}


def targeted_action(router, doc: RenderedDocument, selection: dict, action: str, instruction: str = ""):
    """Renvoie (brouillon | None, message | None, trace)."""
    label, directive, category = ACTIONS[action]
    if action == "custom":
        directive = f"consigne de l'utilisateur : <instruction>{escape(instruction)}</instruction>"
    block = doc.by_id[selection["block_id"]]
    content = (f"{doc.render([block])}\n<user_selection block_id=\"{block['id']}\">"
               f"{escape(selection['quote'])}</user_selection>")
    agent = run_agent(router, "writing", "Writing Agent", ["writing_action"], content, ActionOutput,
                      doc_language=doc.language,
                      values={"action_label": label, "action_instruction": directive},
                      timeout_s=config.SYNC_TIMEOUT_S)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])
    output = agent.output
    if action == "explain":
        return None, output.explanation, trace(agent)

    verifier = drafts.Verifier(doc.blocks, doc.language, user_text=instruction)
    original = selection["quote"]
    accepted, checks = [], []
    for alternative in output.alternatives:
        reason, candidate_checks = verifier.check_replacement(original, alternative, category)
        if reason or alternative == original:
            verifier.drop(reason or "no_change")
            continue
        if not accepted:
            checks = candidate_checks
        accepted.append(alternative)
    record = trace(agent, len(accepted), dict(verifier.dropped))
    if not accepted:
        message = ("Aucune proposition n'a passé les contrôles de fiabilité." if output.alternatives
                   else output.explanation)
        return None, message, record
    anchor = {**selection, "scope": "span", "role": "target"}
    draft = drafts.make_draft(
        agent="writing", category=category, severity="info", kind="replace", anchors=[anchor], original=original,
        replacement=accepted[0], alternatives=accepted[1:], explanation=output.explanation, confidence="medium",
        checks=checks)
    return draft, None, record


# --- Assistant --------------------------------------------------------------
def chat(router, doc: RenderedDocument, history: list[dict], message: str, selection: dict | None = None,
         *, sources: list[dict] | None = None):
    """Renvoie (réponse dict, brouillons, trace)."""
    parts = [doc.render()]
    if sources:
        parts.append(f"<source_labels>{escape(json.dumps(sources, ensure_ascii=False))}</source_labels>")
    if history:
        lines = [f"{m['role']}: {escape(m['content'][:1500])}" for m in history[-10:]]
        parts.append("<history>\n" + "\n".join(lines) + "\n</history>")
    if selection:
        parts.append(f"<user_selection block_id=\"{selection['block_id']}\">{escape(selection['quote'])}</user_selection>")
    parts.append(f"<question>{escape(message)}</question>")
    agent = run_agent(router, "assistant", "Assistant de DocAgent", ["assistant"], "\n".join(parts), AssistantOutput,
                      doc_language=doc.language, timeout_s=config.SYNC_TIMEOUT_S)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])
    output = agent.output
    verifier = drafts.Verifier(doc.blocks, doc.language, user_text=message)
    citations = []
    for citation in output.citations:
        if selection:
            selected = selection["quote"]
            span = (anchoring.locate(selected, citation.quote)
                    if citation.block_id == selection["block_id"] else None)
            if span:
                citations.append({"block_id": citation.block_id, "quote": selected[span[0]:span[1]]})
            else:
                verifier.drop("citation_outside_selection")
            continue
        anchor = verifier.anchor(citation.block_id, citation.quote, unique=False, editable=False)
        if anchor:
            citations.append({"block_id": anchor["block_id"], "quote": anchor["quote"]})
        else:
            verifier.drop("citation_not_found")
    found = drafts.from_writing(output.suggestions, verifier, agent="assistant")
    if selection:
        scoped = [suggestion for suggestion in found if all(
            anchor["block_id"] == selection["block_id"]
            and selection["start"] <= anchor["start"] <= anchor["end"] <= selection["end"]
            for anchor in suggestion["anchors"]
        )]
        if len(scoped) != len(found):
            verifier.dropped["outside_selection"] += len(found) - len(scoped)
        found = scoped
    scoped_action = selection and output.type == "action_request"
    if scoped_action:
        content = "Choisissez le contexte Document entier pour lancer cette action."
    else:
        content = output.message
    answer = {"response_type": "answer" if scoped_action else output.type, "content": content, "citations": citations,
              "action": output.action if output.type == "action_request" and not selection else None}
    return answer, found, trace(agent, len(found), dict(verifier.dropped))


# --- Synthèse ---------------------------------------------------------------
def summarize(router, doc: RenderedDocument, conflicts: list[str], *, detail: str = "standard",
              length_words: int | None = None, length_paragraphs: int | None = None):
    content = doc.render()
    preferences = {"detail": detail, "target_words": length_words, "target_paragraphs": length_paragraphs}
    content += f"\n<summary_preferences>\n{json.dumps(preferences)}\n</summary_preferences>"
    if conflicts:
        content += "\n<conflicts>\n" + "\n".join(escape(c) for c in conflicts) + "\n</conflicts>"
    agent = run_agent(router, "summarization", "Summarization Agent", ["summarization"], content, SummaryOutput,
                      doc_language=doc.language, timeout_s=config.SYNC_TIMEOUT_S)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])
    texts = {b["id"]: block_text(b) for b in doc.blocks}
    dropped: dict = {}

    def drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    summary: dict = {}
    for key in ("executive_summary", "key_points", "decisions", "actions", "open_questions", "caveats"):
        kept = []
        for item in getattr(agent.output, key):
            data = item.model_dump()
            data["source_block_ids"] = list(dict.fromkeys(i for i in data["source_block_ids"] if i in texts))
            if not data["source_block_ids"]:
                drop("no_source")
                continue
            sources = "\n".join(texts[i] for i in data["source_block_ids"])
            if entities.hard_entities(data["text"]) - entities.hard_entities(sources):
                drop("new_entity")
                continue
            if key == "actions":
                for name in ("owner", "due"):
                    if data[name] and not anchoring.locate(sources, data[name]):
                        data[name] = None
                        drop(f"unsourced_{name}")
            kept.append(data)
        summary[key] = kept
    record = trace(agent, sum(len(v) for v in summary.values()), dropped)
    return summary, sum(dropped.values()), record


# --- Restructuration --------------------------------------------------------
def restructure(router, doc: RenderedDocument, template_id: str, conflicts: list[str], user_answers: list[str]):
    """Renvoie (proposition dict, trace). Les identifiants de blocs sont attribués par l'appelant."""
    template = get_template(template_id)
    spec = json.dumps({"id": template.id, "name": template.name, "sections": list(template.sections),
                       "checklist": [c["label"] for c in template.checklist]}, ensure_ascii=False)
    content = f"{doc.render()}\n<template>\n{spec}\n</template>"
    if user_answers:
        content += "\n<user_answers>\n" + "\n".join(escape(a) for a in user_answers) + "\n</user_answers>"
    if conflicts:
        content += "\n<conflicts>\n" + "\n".join(escape(c) for c in conflicts) + "\n</conflicts>"
    agent = run_agent(router, "structure", "Structure Agent", ["structure"], content, StructureOutput,
                      doc_language=doc.language, values={"template_name": template.name})
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])

    texts = {b["id"]: block_text(b) for b in doc.blocks}
    titles = {anchoring.normalize(s["title"]).lower() for s in template.sections if s.get("title")}
    answers = "\n".join(user_answers)
    blocks, unsourced = [], []
    for index, item in enumerate(agent.output.blocks):
        data = item.model_dump()
        data["source_block_ids"] = [i for i in data["source_block_ids"] if i in texts]
        data["is_placeholder"] = bool(PLACEHOLDER.search(data["text"]))
        section_title = data["type"] == "heading" and anchoring.normalize(data["text"]).lower() in titles
        plain = PLACEHOLDER.sub(" ", data["text"])
        sources = "\n".join(texts[i] for i in data["source_block_ids"]) + "\n" + answers
        if not section_title:
            allowed = sources + "\n" + "\n".join(s.get("title") or "" for s in template.sections)
            allowed += "\n" + template.name + "\nResponsable Échéance Date Lieu"
            introduced = entities.new_entities(plain, allowed)
            no_source = not data["source_block_ids"] and not data["is_placeholder"] and data["type"] != "heading"
            if introduced or no_source:
                unsourced.append({"index": index, "entities": introduced})
        blocks.append(data)

    missing = coverage.unplaced(doc.blocks, blocks)
    known = {i for i in agent.output.unplaced_block_ids if i in texts}
    unplaced_ids = [b["id"] for b in doc.blocks if b["id"] in set(missing) | known]
    total = len([b for b in doc.blocks if texts[b["id"]].strip()])
    proposal = {"template_id": template.id, "blocks": blocks, "unsourced": unsourced,
                "coverage": {"covered": total - len(unplaced_ids), "total": total, "unplaced_block_ids": unplaced_ids},
                "notes": agent.output.notes}
    return proposal, trace(agent, len(blocks), {"unsourced": len(unsourced)} if unsourced else {})


def render_language(blocks: list[dict]) -> str:
    return detect_language("\n".join(block_text(b) for b in blocks)) or "fr"
