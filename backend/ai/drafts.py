"""Brouillons de suggestion unifiés et vérification déterministe (README §17.6 et §23.3)."""

import hashlib
from collections import Counter

from ai.context import block_text, document_text
from ai.verification import anchors as anchoring
from ai.verification import entities, markup

FAMILY = {
    **dict.fromkeys(["spelling", "grammar", "punctuation"], "corrections"),
    **dict.fromkeys(["clarity", "ambiguity", "style", "simplification", "tone", "repetition"], "clarity"),
    **dict.fromkeys(["contradiction", "inconsistency"], "coherence"),
    "missing_info": "missing",
    "structure": "structure",
}
EPISTEMIC = {"corrections": "correction", "clarity": "suggestion", "coherence": "inference",
             "missing": "missing", "structure": "inference"}


def fingerprint(category: str, original: str, replacement: str) -> str:
    raw = f"{category}|{anchoring.normalize(original or '').lower()}|{anchoring.normalize(replacement or '').lower()}"
    return hashlib.sha256(raw.encode()).hexdigest()


class Verifier:
    """Contrôles sur les extraits cités ; compte les éléments écartés par motif."""

    def __init__(self, blocks: list[dict], language: str = "fr", user_text: str = ""):
        self.blocks = {b["id"]: b for b in blocks}
        self.order = {b["id"]: i for i, b in enumerate(blocks)}
        self.text = document_text(blocks)
        self.allowed = self.text + "\n" + user_text
        self.language = language
        self.dropped: Counter = Counter()

    def drop(self, reason: str):
        self.dropped[reason] += 1

    def anchor(self, block_id: str, quote: str, *, role: str = "target", unique: bool = True,
               editable: bool = True) -> dict | None:
        block = self.blocks.get(block_id)
        if not block or (editable and block["type"] in ("table", "code")):
            return None
        text = block_text(block)
        found = anchoring.occurrences(text, quote)
        if not found or (unique and len(found) > 1):
            return None
        start, end = found[0]
        return {"block_id": block_id, "start": start, "end": end, "quote": text[start:end], "scope": "span", "role": role}

    def block_anchor(self, block_id: str, role: str = "target") -> dict | None:
        block = self.blocks.get(block_id)
        if not block:
            return None
        text = block_text(block)
        return {"block_id": block_id, "start": 0, "end": len(text), "quote": text, "scope": "block", "role": role}

    def check_replacement(self, original: str, replacement: str, category: str):
        """Renvoie (motif de rejet | None, liste des contrôles)."""
        checks = [{"name": "anchor_found", "passed": True}]
        if markup.adds_markup(replacement, original):
            return "markup", checks
        checks.append({"name": "no_markup", "passed": True})
        if entities.new_entities(replacement, self.allowed):
            return "new_entity", checks
        checks.append({"name": "no_new_entities", "passed": True})
        if replacement and entities.lost_entities(original, replacement):
            return "lost_entity", checks
        checks.append({"name": "entities_preserved", "passed": True})
        if replacement and len(original) > 15:
            low, high = (0.2, 1.5) if category == "simplification" else (0.3, 2.5)
            ratio = len(replacement) / len(original)
            checks.append({"name": "length_ratio", "passed": low <= ratio <= high, "detail": f"{ratio:.2f}"})
        return None, checks


def make_draft(*, agent: str, category: str, severity: str, kind: str, anchors: list[dict], explanation: str,
               confidence: str, checks: list[dict], original: str | None = None, replacement: str | None = None,
               alternatives: list[str] | None = None, options: list[dict] | None = None,
               allow_custom: bool = False, question: dict | None = None, title: str | None = None,
               group_key: str | None = None, epistemic: str | None = None) -> dict:
    family = FAMILY[category]
    key_original = original or " / ".join(a["quote"] for a in anchors)
    key_replacement = replacement or (question or {}).get("text") or "|".join(o["label"] for o in options or [])
    return {
        "agent": agent, "family": family, "category": category, "severity": severity, "kind": kind,
        "title": title, "anchors": anchors, "original": original, "replacement": replacement,
        "alternatives": alternatives or [], "options": options or [], "allow_custom": allow_custom,
        "question": question, "explanation": explanation, "epistemic": epistemic or EPISTEMIC[family],
        "confidence": confidence,
        "verification": {"status": "warning" if any(not c["passed"] for c in checks) else "passed", "checks": checks},
        "conflict_group": None, "group_key": group_key,
        "fingerprint": fingerprint(category, key_original, key_replacement),
        "status": "pending", "decision": None, "parent_suggestion_id": None,
    }


def from_writing(items, verifier: Verifier, agent: str = "writing") -> list[dict]:
    drafts = []
    for item in items:
        anchor = verifier.anchor(item.block_id, item.quote)
        if not anchor:
            verifier.drop("anchor_not_found")
            continue
        original = anchor["quote"]
        replacement, alternatives = None, []
        checks = [{"name": "anchor_found", "passed": True}]
        question = None
        if item.kind == "question":
            question = {"text": item.question, "answer_type": "text",
                        "insert": {"position": "replace", "block_id": item.block_id, "quote": original,
                                   "template": "{{answer}}"}}
        else:
            candidates = [""] if item.kind == "delete" else [c for c in [item.replacement, *item.alternatives] if c]
            reason, accepted = None, []
            for candidate in candidates:
                reason, candidate_checks = verifier.check_replacement(original, candidate, item.category)
                if reason is None and candidate != original:
                    if not accepted:
                        checks = candidate_checks
                    accepted.append(candidate)
            if not accepted:
                verifier.drop(reason or "no_change")
                continue
            replacement, alternatives = accepted[0], accepted[1:]
        drafts.append(make_draft(
            agent=agent, category=item.category, severity=item.severity, kind=item.kind, anchors=[anchor],
            original=original, replacement=replacement, alternatives=alternatives, question=question,
            explanation=item.explanation, confidence=item.confidence, checks=checks, group_key=item.group_key,
        ))
    return drafts


def from_coherence(output, verifier: Verifier) -> list[dict]:
    drafts = []
    for issue in output.issues:
        evidence = [a for q in issue.anchors
                    if (a := verifier.anchor(q.block_id, q.quote, role="evidence", unique=False, editable=False))]
        if len(evidence) < 2:
            verifier.drop("anchor_not_found")
            continue
        options = []
        for option in issue.options:
            patches = []
            for patch in option.patches:
                anchor = verifier.anchor(patch.block_id, patch.quote, unique=False)
                # La valeur proposée doit exister dans le document (jamais inventée).
                from_document = (anchoring.normalize(patch.replacement).lower()
                                 in anchoring.normalize(verifier.text).lower())
                if not anchor or not from_document:
                    break
                patches.append({"block_id": patch.block_id, "quote": anchor["quote"], "start": anchor["start"],
                                "replacement": patch.replacement})
            if patches and len(patches) == len(option.patches):
                options.append({"option_id": f"opt_{len(options) + 1}", "label": option.label, "patches": patches})
            else:
                verifier.drop("option_not_from_document")
        if not options and not issue.allow_custom:
            verifier.drop("no_valid_option")
            continue
        drafts.append(make_draft(
            agent="coherence", category=issue.category, severity=issue.severity, kind="resolve_choice",
            title=issue.title, anchors=evidence, options=options, allow_custom=issue.allow_custom,
            explanation=issue.explanation, confidence=issue.confidence,
            checks=[{"name": "anchor_found", "passed": True}, {"name": "options_from_document", "passed": True}],
        ))
    return drafts


def from_completeness(output, verifier: Verifier) -> list[dict]:
    drafts = []
    for missing in output.missing:
        insert = missing.insert
        if "{{answer}}" not in insert.template:
            verifier.drop("invalid_template")
            continue
        if insert.position == "replace":
            anchor = verifier.anchor(insert.block_id, insert.quote or "")
            kept = insert.template.replace("{{answer}}", " ")
            if anchor and not entities.vocabulary(anchor["quote"]) <= entities.vocabulary(kept):
                verifier.drop("template_loses_words")
                continue
        else:
            anchor = verifier.block_anchor(insert.block_id)
        if not anchor:
            verifier.drop("anchor_not_found")
            continue
        if entities.hard_entities(insert.template.replace("{{answer}}", "")) - entities.hard_entities(verifier.allowed):
            verifier.drop("new_entity")
            continue
        drafts.append(make_draft(
            agent="completeness", category="missing_info", severity=missing.severity, kind="question",
            anchors=[anchor], explanation=missing.explanation, confidence=missing.confidence,
            question={"text": missing.question, "answer_type": missing.answer_type,
                      "checklist_item_id": missing.item_id,
                      "insert": {"position": insert.position, "block_id": insert.block_id,
                                 "quote": anchor["quote"] if insert.position == "replace" else None,
                                 "template": insert.template}},
            checks=[{"name": "anchor_found", "passed": True}, {"name": "template_valid", "passed": True}],
        ))
    return drafts


_ISSUE_TITLES = {"NO_TITLE": "Titre absent", "NO_HEADINGS": "Aucun intertitre", "MIXED_CONTENT": "Contenus mélangés",
                 "SCATTERED_INFORMATION": "Informations dispersées", "LONG_PARAGRAPH": "Paragraphe trop long",
                 "INCONSISTENT_LIST": "Liste incohérente"}


def from_analyzer(output, verifier: Verifier) -> list[dict]:
    drafts = []
    for issue in output.structure_issues:
        anchor = next((a for bid in issue.block_ids if (a := verifier.block_anchor(bid))), None)
        if not anchor:
            verifier.drop("anchor_not_found")
            continue
        drafts.append(make_draft(
            agent="analyzer", category="structure", severity="info", kind="comment", anchors=[anchor],
            title=_ISSUE_TITLES[issue.code], explanation=issue.explanation, confidence="medium",
            checks=[{"name": "anchor_found", "passed": True}],
        ))
    return drafts
