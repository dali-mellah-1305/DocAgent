"""Compréhension de la demande et plan déterministe (README1 §§9–10)."""

import json
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal

from pydantic import Field

from ai.agents.base import run_agent, trace
from ai.context import RenderedDocument, block_text, escape
from ai.extraction import SUBJECTS
from ai.orchestrator import AgentFailure
from ai.schemas import Strict

OperationName = Literal[
    "spelling_correction", "grammar_correction", "repetition_removal", "tone_rewrite", "rephrasing",
    "shortening", "accessibility_rewrite", "structure_improvement", "add_sections", "summarization",
    "translation", "consistency_check", "reference_verification", "error_explanation",
    "version_comparison", "question_answering", "full_review", "completeness_check", "extraction",
    "content_generation",
]
RequestMode = Literal["correct", "rephrase", "summarize", "translate", "analyze"]
Detail = Literal["brief", "standard", "detailed"]


class Scope(Strict):
    type: Literal["document", "paragraph", "section", "selection"] = "document"
    index: int | None = Field(default=None, ge=1, le=500)
    index_end: int | None = Field(default=None, ge=1, le=500)
    position: Literal["first", "last"] | None = None
    section_title: str | None = Field(default=None, max_length=200)


class Parameters(Strict):
    tone: Literal["professional", "formal", "neutral", "friendly", "concise"] | None = None
    length_words: int | None = Field(default=None, ge=20, le=2000)
    length_paragraphs: int | None = Field(default=None, ge=1, le=20)
    version_ref: Literal["previous", "first"] | None = None


class Operation(Strict):
    name: OperationName
    evidence: str = Field(min_length=2, max_length=300)
    scope: Scope | None = None
    params: Parameters = Field(default_factory=Parameters)


class IntentOutput(Strict):
    operations: list[Operation] = Field(default_factory=list, max_length=6)
    scope: Scope = Field(default_factory=Scope)
    mode: Literal["edit", "analyze_only", "answer"] = "answer"
    detail_level: Detail = "standard"
    confidence: Literal["low", "medium", "high"] = "medium"
    clarification: str | None = Field(default=None, max_length=300)


@dataclass
class Step:
    operation: str
    blocks: list[dict]
    label: str
    scope: str
    params: Parameters
    selection: dict | None = None
    narrowed: bool = False  # portée choisie explicitement (sections, paragraphes), plus étroite que le document

    def public(self) -> dict:
        return {"operation": self.operation, "label": self.label, "scope": self.scope,
                "block_ids": [b["id"] for b in self.blocks]}


@dataclass
class Plan:
    steps: list[Step] = field(default_factory=list)
    adjustments: list[dict] = field(default_factory=list)
    detail: Detail = "standard"
    clarification: str | None = None


MODES: dict[str, OperationName] = {
    "correct": "grammar_correction", "rephrase": "rephrasing", "summarize": "summarization",
    "translate": "translation", "analyze": "full_review",
}
WRITING = {"spelling_correction", "grammar_correction", "repetition_removal"}
REWRITE = {"tone_rewrite", "rephrasing", "shortening", "accessibility_rewrite"}
SUPPORTED = WRITING | REWRITE | {
    "summarization", "consistency_check", "completeness_check", "error_explanation", "version_comparison",
    "question_answering", "full_review", "structure_improvement", "extraction", "reference_verification",
    "content_generation",
}
LABELS = {
    "correction": "Corriger l’orthographe et la grammaire",
    "repetition_removal": "Repérer les répétitions",
    "tone_rewrite": "Adapter le ton",
    "rephrasing": "Reformuler",
    "shortening": "Raccourcir",
    "accessibility_rewrite": "Simplifier le langage",
    "summarization": "Résumer",
    "consistency_check": "Vérifier la cohérence",
    "completeness_check": "Vérifier la complétude",
    "error_explanation": "Expliquer les points à corriger",
    "version_comparison": "Comparer les versions",
    "question_answering": "Répondre à la question",
    "full_review": "Analyser le document",
    "structure_improvement": "Préparer une restructuration",
    "extraction": "Extraire les informations demandées",
    "reference_verification": "Vérifier les documents de référence",
    "content_generation": "Rédiger à partir du document",
}
CALL_COST = {"consistency_check": 2, "completeness_check": 2, "full_review": 5, "version_comparison": 0}
MAX_CALLS = 8
QUESTION_WORDS = re.compile(
    r"\b(?:quel\w*|qui|quoi|quand|combien|comment|pourquoi|ou (?:est|sont|se)|"
    r"what|which|who|whom|when|where|why|how)\b"
)
EDIT_WORDS = re.compile(
    r"\b(?:corrige\w*|reformule\w*|reecri\w*|modifi\w*|supprime\w*|ajoute\w*|remplace\w*|tradui\w*|"
    r"redige\w*|ecri\w*|raccourci\w*|fix|rewrite|edit|delete|translate|write)\b"
)
NO_EDITS = re.compile(
    r"\b(?:sans (?:rien )?(?:modifier|changer|reecrire|appliquer|corriger)|"
    r"ne (?:rien |pas )?(?:modifie|change|reecris|applique))\b"
    r"(?! (?:le sens|le reste|la structure|les autres|les faits|les chiffres|les dates|le ton))"
)
ORDINALS = {
    "premier": 1, "first": 1, "deuxieme": 2, "second": 2, "troisieme": 3, "third": 3,
    "quatrieme": 4, "fourth": 4, "cinquieme": 5, "fifth": 5,
}
# Opérations qui produisent des modifications : une portée introuvable y demande une précision.
EDITING = WRITING | REWRITE | {"correction", "structure_improvement"}
# « Sections 5, 6, 7 and 8 », « sections 3 à 5 », « section n° 11 ».
SECTION_LIST = r"(\d{1,3}(?!\d)(?:\s*(?:,|;|&|\bet\b|\band\b|-|–|\ba\b|\bto\b)\s*\d{1,3}(?!\d))*)"
_RANGE = r"(\d{1,3})\s*(?:-|–|\ba\b|\bto\b)\s*(\d{1,3})"
# Rédaction d'un nouveau texte à partir du document : « transforme mon CV en lettre de motivation »,
# « rédige un e-mail de présentation », « write a cover letter ». Entre le verbe et le type de texte, seuls des
# mots de liaison sont admis, pour ne pas confondre « fais un résumé des e-mails » avec une rédaction.
GENERATION = re.compile(
    r"\b(?:transform\w*|convert\w*|redige\w*|redaction|ecri\w*|fai[st]|faire|genere\w*|cree\w*|creer|prepare\w*|"
    r"compose\w*|write|draft|create|turn|make|generate)\s+"
    r"(?:[ld]['’]\s*|(?:moi|nous|le|la|les|ce|cet|cette|mon|ma|mes|du|de|des|cv|document|texte|rapport|projet|"
    r"profil|contenu|it|this|my|the)\s+)*"
    r"(?:(?:en|sous forme d['’]|un|une|as|into|a|an)\s+)*"
    r"(?:lettres? de motivation|lettres? de candidature|cover letters?|lettres?|e-?mails?|mails?|courriels?|"
    r"posts?|publications?|bio(?:graphie)?s?|pitch|discours|speech|annonces?|communiques?|articles?|"
    r"profils? linkedin|presentations? (?:de moi|personnelles?)|messages? de (?:presentation|candidature))\b"
)
REFERENCE_DOCS = re.compile(
    r"\b(?:documents? de reference|reference documents?|references? jointes?|autres? documents?|other documents?|guide)\b"
)


def normalized(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def _fast_summary(prompt: str, last_summary: bool) -> IntentOutput | None:
    text = normalized(prompt).rstrip(".!? ")
    summary = re.fullmatch(
        r"(?:(?:je veux|donne[- ]moi|fais[- ]moi|refais|genere|redige)\s+)?"
        r"(?:un |une |le |la )?(?:resum(?:e|er)|synthese)"
        r"(?:\s+(?:plus detaille[e]?|detaille[e]?|plus court[e]?|court[e]?|plus bref|bref))?"
        r"(?:\s+(?:du document|du passage|de ce texte|s'il te plait))*", text,
    )
    follow_up = last_summary and re.fullmatch(r"(?:plus detaille[e]?|plus court[e]?|developpe|approfondis)", text)
    if not (summary or follow_up):
        return None
    detail = "detailed" if re.search(r"detail|developpe|approfondis", text) else (
        "brief" if re.search(r"court|bref", text) else "standard")
    return IntentOutput(
        operations=[Operation(name="summarization", evidence=prompt[:300])],
        mode="analyze_only", detail_level=detail, confidence="high",
    )


def _fast_request(prompt: str) -> IntentOutput | None:
    """Raccourcis fermés pour les demandes courantes à opération unique."""
    text = normalized(prompt).rstrip(".!? ")
    if "\n" in prompt or len(text) > 220 or re.search(
        r"[,;\n]|\b(?:ignore|oublie|puis|ensuite|ainsi que|sur internet|source externe|reference externe)\b", text,
    ):
        return None
    evidence = prompt[:300]
    if GENERATION.search(text) and not re.search(
        r"\b(?:corrige\w*|tradui\w*|analyse\w*|verifie\w*|compare\w*|extrai\w*|explique\w*)\b", text,
    ):
        return IntentOutput(operations=[Operation(name="content_generation", evidence=evidence)],
                            mode="answer", confidence="high")
    correct = re.fullmatch(
        r"corrige(?:r)?(?: uniquement| seulement)? (?:les fautes(?: d['’]orthographe)?|l['’]orthographe|la grammaire)"
        r"(?: (?:du document|de ce (?:document|texte|passage)|"
        r"du (?:premier|deuxieme|troisieme|quatrieme|cinquieme|dernier) paragraphe|du paragraphe [1-9][0-9]{0,2}))?"
        r"(?: sans (?:toucher au|modifier le) reste(?: du document)?)?", text,
    )
    if correct:
        scope = _exclusive_paragraph(text)
        # Un périmètre non résolu requiert l'analyseur au lieu d'élargir la correction.
        if scope is None and any(word in text for word in ("paragraphe", "section", "conclusion", "introduction", "selec")):
            return None
        if scope or re.fullmatch(
            r"corrige(?:r)?(?: uniquement| seulement)? (?:les fautes(?: d['’]orthographe)?|l['’]orthographe|la grammaire)"
            r"(?: (?:du document|de ce document|de ce texte))?", text,
        ):
            return IntentOutput(operations=[Operation(name="grammar_correction", evidence=evidence, scope=scope)],
                                mode="edit", confidence="high")
    article = r"(?:(?:les|la|le|l['’]|des|ses|mes|ces|the) ?)?"
    # « les skills », « donner moi les certifs » : un sujet d'extraction connu, sans autre consigne.
    if re.fullmatch(
        r"(?:(?:donne\w*|montre\w*|affiche\w*|liste\w*|cite\w*|recupere\w*|trouve\w*|give|show|list|get)"
        r"(?:[- ]?(?:moi|me|nous))? )?(?:(?:seulement|uniquement|exclusivement|juste|only) )?"
        rf"{article}(?:{SUBJECTS})(?: (?:et|and) {article}(?:{SUBJECTS}))*"
        r"(?: (?:du|de ce|de la|dans le|of the|in the) (?:document|cv|texte|fiche|profil))?", text,
    ):
        return IntentOutput(operations=[Operation(name="extraction", evidence=evidence)], mode="answer", confidence="high")
    if re.fullmatch(
        r"(?:extrais|extraire|extrait|extracter|extract)(?: seulement| uniquement| exclusivement| juste| only)? "
        rf"{article}[\w'’ -]{{3,135}}", text,
    ) and not re.search(
        r"\b(?:corrige\w*|resume\w*|compare\w*|verifie\w*|explique\w*|tradui\w*|analyse\w*|modifi\w*)\b", text,
    ):
        if any(word in text for word in ("paragraphe", "section", "conclusion", "introduction", "selec")):
            return None
        return IntentOutput(operations=[Operation(name="extraction", evidence=evidence)], mode="answer", confidence="high")
    question = re.fullmatch(
        r"(?:quell?e?s? (?:est|sont|etaient|etait)|qui (?:est|sont|a|doit)|"
        r"quand (?:est|sont|a|sera)|combien (?:de|y a)|ou (?:est|se trouve)) [\w'’ -]{3,165}", text,
    ) or re.fullmatch(  # interrogatif en fin de phrase : « idee de projet quel est »
        r"[\w'’ -]{3,165} (?:quell?e?s? (?:est|sont)|c['’ ]?est (?:quoi|qui|quand|combien|ou))", text,
    )
    if question and not re.search(r"\b(?:et|ou)\b", text):
        if not any(word in text for word in ("paragraphe", "section", "conclusion", "introduction", "selec")):
            return IntentOutput(operations=[Operation(name="question_answering", evidence=evidence)],
                                mode="answer", confidence="high")
    return None


def understand(router, prompt: str, doc: RenderedDocument, selection: dict | None,
               mode: RequestMode | None, last_summary: bool) -> tuple[IntentOutput, list]:
    fast = _fast_summary(prompt, last_summary) if prompt else None
    if fast and mode in (None, "summarize"):
        return fast, []
    if not mode and (fast := _fast_request(prompt)):
        return fast, []
    if mode and not prompt:
        operation = MODES[mode]
        intent_mode = "analyze_only" if mode in ("summarize", "analyze") else "edit"
        return IntentOutput(operations=[Operation(name=operation, evidence=mode)],
                            mode=intent_mode, confidence="high"), []
    metadata = {"language": doc.language, "selection": bool(selection),
                "paragraph_count": sum(b["type"] == "paragraph" for b in doc.blocks),
                "previous_answer_was_summary": last_summary, "mode": mode}
    content = (f"<context>{json.dumps(metadata)}</context>\n"
               f"<request>{escape(prompt)}</request>")
    result = run_agent(router, "intent", "Analyseur d’intention", ["intent"],
                       content, IntentOutput, doc_language=doc.language, timeout_s=20)
    record = trace(result)
    if not result.ok:
        raise AgentFailure(result.error_code or "LLM_PROVIDER_ERROR", [record])
    return result.output, [record]


def _numbers(chunk: str) -> list[int]:
    numbers = []
    for start, end in re.findall(_RANGE, chunk):
        if int(start) <= int(end) <= int(start) + 30:
            numbers.extend(range(int(start), int(end) + 1))
    numbers.extend(int(value) for value in re.findall(r"\d{1,3}", re.sub(_RANGE, " ", chunk)))
    return list(dict.fromkeys(numbers))


def section_numbers(text: str) -> list[int]:
    """Numéros de sections cités dans la demande, dans l'ordre et sans doublon."""
    found = []
    for match in re.finditer(rf"\bsections?\s+(?:n[°o]\s*)?{SECTION_LIST}", normalized(text)):
        found.extend(_numbers(match[1]))
    return list(dict.fromkeys(found))


def _extent(doc: RenderedDocument, start: int) -> range:
    level = doc.blocks[start].get("level", 1)
    end = next((i for i in range(start + 1, len(doc.blocks))
                if doc.blocks[i]["type"] == "heading" and doc.blocks[i].get("level", 1) <= level), len(doc.blocks))
    return range(start, end)


def _bare(title: str) -> str:
    """« 5. Technical Architecture » et « Technical Architecture » désignent la même section."""
    return re.sub(r"^(?:section\s+)?\d{1,3}(?:\.\d{1,3})*[.):]?\s*", "", normalized(title)).strip(" :.")


def _numbered(doc: RenderedDocument, wanted: list[int]) -> tuple[list[dict], str]:
    heads = {}
    for index, block in enumerate(doc.blocks):
        match = re.match(r"(?:section\s+)?(\d{1,3})(?:\.(?!\d)|\)|:|\s|$)", normalized(block_text(block)))
        if block["type"] == "heading" and match:
            heads.setdefault(int(match[1]), index)
    missing = [number for number in wanted if number not in heads]
    if missing:
        raise ValueError(f"Le document ne contient pas de section numérotée {', '.join(map(str, missing))}.")
    indexes = sorted({index for number in wanted for index in _extent(doc, heads[number])})
    label = f"Section {wanted[0]}" if len(wanted) == 1 else "Sections " + ", ".join(map(str, sorted(wanted)))
    return [doc.blocks[index] for index in indexes], label


def resolve(doc: RenderedDocument, scope: Scope, selection: dict | None,
            numbers: list[int] | tuple = ()) -> tuple[list[dict], str]:
    if selection:
        block = doc.by_id[selection["block_id"]]
        return [{**block, "text": selection["quote"]}], "Passage sélectionné"
    if not numbers and scope.type == "section" and scope.section_title:
        listed = re.fullmatch(rf"(?:sections?\s+)?(?:n[°o]\s*)?{SECTION_LIST}", normalized(scope.section_title))
        numbers = _numbers(listed[1]) if listed else ()
    if numbers:
        return _numbered(doc, list(numbers))
    if scope.type == "document":
        return doc.blocks, "Document entier"
    if scope.type == "paragraph":
        paragraphs = [b for b in doc.blocks if b["type"] == "paragraph"]
        index = 1 if scope.position == "first" else len(paragraphs) if scope.position == "last" else scope.index
        end = scope.index_end or index
        if index and end and index <= end <= len(paragraphs):
            label = f"Paragraphe {index}" if index == end else f"Paragraphes {index} à {end}"
            return paragraphs[index - 1:end], label
        raise ValueError(f"Le document contient {len(paragraphs)} paragraphe(s). Quel passage voulez-vous traiter ?")
    if scope.type == "section" and scope.section_title:
        title = _bare(scope.section_title)
        headings = [i for i, b in enumerate(doc.blocks) if b["type"] == "heading"]
        matches = [i for i in headings if _bare(block_text(doc.blocks[i])) == title]
        if not matches and len(title) >= 4:
            matches = [i for i in headings if title in _bare(block_text(doc.blocks[i]))]
        if len(matches) == 1:
            extent = _extent(doc, matches[0])
            return doc.blocks[extent.start:extent.stop], f"Section « {block_text(doc.blocks[matches[0]])} »"
    raise ValueError("Sélectionnez le passage ou indiquez un titre de section exact.")


def _exclusive_paragraph(text: str) -> Scope | None:
    if not re.search(r"\b(?:uniquement|seulement|sans toucher au reste|sans modifier le reste|only)\b", text):
        return None
    number = re.search(r"\b(?:paragraphe|paragraph) ([1-9][0-9]{0,2})\b", text)
    if number and int(number[1]) <= 500:
        return Scope(type="paragraph", index=int(number[1]))
    ordinal = re.search(r"\b(\w+) (?:paragraphe|paragraph)\b", text)
    if ordinal and ordinal[1] in ORDINALS:
        return Scope(type="paragraph", index=ORDINALS[ordinal[1]])
    if ordinal and ordinal[1] in {"dernier", "last"}:
        return Scope(type="paragraph", position="last")
    return None


def _answerable(intent: IntentOutput, prompt: str) -> bool:
    """Une question sur le contenu reçoit une réponse, même vague, plutôt qu'une demande de précision."""
    text = normalized(prompt)
    return (bool(prompt.rstrip().endswith("?") or QUESTION_WORDS.search(text))
            and {op.name for op in intent.operations} <= {"question_answering"}
            and not EDIT_WORDS.search(text))


def make_plan(intent: IntentOutput, doc: RenderedDocument, prompt: str, selection: dict | None,
              mode: RequestMode | None, max_words: int, *, references: bool = False) -> Plan:
    plan = Plan(detail=intent.detail_level)
    if intent.clarification or intent.confidence == "low":
        if not _answerable(intent, prompt):
            plan.clarification = intent.clarification or "Quelle action souhaitez-vous effectuer sur ce document ?"
            return plan
        # L'agent de réponse dira si le document ne contient pas l'information.
        intent = IntentOutput(operations=[Operation(name="question_answering", evidence=prompt[:300])],
                              mode="answer", detail_level=intent.detail_level)
    user_text = normalized(prompt)
    read_only = intent.mode == "analyze_only" or mode == "analyze" or bool(NO_EDITS.search(user_text))
    exclusive_scope = _exclusive_paragraph(user_text)
    # Les numéros de sections écrits dans la demande font foi, même si l'analyseur ne les a pas repris.
    named_sections = [] if selection or exclusive_scope else section_numbers(prompt)
    pending = intent.operations
    if mode:
        matching = [op for op in pending if op.name == MODES[mode]]
        pending = matching[:1] or [Operation(name=MODES[mode], evidence=mode)]
    seen = set()
    budget = MAX_CALLS
    for op in pending:
        evidence = normalized(op.evidence)
        if not mode and (not evidence or evidence not in user_text):
            plan.adjustments.append({"code": "UNPROVEN_OPERATION", "operation": op.name})
            continue
        if op.name not in SUPPORTED:
            plan.adjustments.append({"code": "OPERATION_UNAVAILABLE", "operation": op.name})
            continue
        name = op.name
        if name in REWRITE | {"summarization"} and GENERATION.search(user_text):
            # « transforme le CV en lettre de motivation » produit un nouveau texte, pas une réécriture du document.
            name = "content_generation"
            plan.adjustments.append({"code": "GENERATION_REQUEST", "operation": op.name})
        if read_only and name in WRITING | REWRITE | {"structure_improvement"}:
            name = "error_explanation"
            plan.adjustments.append({"code": "READ_ONLY", "operation": op.name})
        if name in {"spelling_correction", "grammar_correction"}:
            name = "correction"
        if name == "reference_verification" and not references and not REFERENCE_DOCS.search(user_text):
            # « cross-referencing sections » sans document joint : une question sur ce document.
            name = "question_answering"
            plan.adjustments.append({"code": "NO_REFERENCE_DOCUMENT", "operation": op.name})
        scope = exclusive_scope or op.scope or intent.scope
        try:
            blocks, label = resolve(doc, scope, selection,
                                    named_sections if scope.type in ("document", "section") else ())
        except ValueError as exc:
            if name in EDITING:
                return Plan(clarification=str(exc))
            # Une lecture ne modifie rien : répondre sur le document entier plutôt que d'interrompre.
            blocks, label = doc.blocks, "Document entier"
            plan.adjustments.append({"code": "SCOPE_WIDENED", "operation": name, "message": str(exc)})
        if RenderedDocument(doc.id, blocks).words > max_words:
            return Plan(clarification=f"La demande dépasse {max_words} mots. Sélectionnez un passage plus court.")
        if name in REWRITE and len([b for b in blocks if b["type"] not in ("table", "code")]) > 3:
            return Plan(clarification="Pour une réécriture, sélectionnez un passage ou jusqu’à trois blocs de texte.")
        if name in {"structure_improvement", "version_comparison"} and (selection or len(blocks) != len(doc.blocks)):
            return Plan(clarification="Cette opération s’applique au document entier. Choisissez ce contexte pour continuer.")
        key = (name, tuple(b["id"] for b in blocks), op.params.model_dump_json())
        if key in seen:
            continue
        seen.add(key)
        cost = CALL_COST.get(name, len(blocks) if name in REWRITE else 1)
        if cost > budget:
            return Plan(clarification="La demande combine trop d’opérations. Choisissez celles à traiter en premier.")
        budget -= cost
        plan.steps.append(Step(name, blocks, LABELS[name], label, op.params, selection,
                               narrowed=len(blocks) < len(doc.blocks)))
    if not plan.steps:
        plan.clarification = ("Cette opération est indisponible dans ce contexte. Précisez une autre demande."
                              if plan.adjustments else "Précisez le résultat attendu pour ce document.")
    return plan
