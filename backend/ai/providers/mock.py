"""Fournisseur SIMULÉ, pour les tests et le développement sans clé.

Ce n'est PAS une IA : quelques règles écrites pour le document de démonstration (README §31.1).
Refusé au démarrage lorsque APP_ENV vaut « demo » ou « prod ».
"""

import json
import re

from ai.providers.base import LLMError, LLMRequest, LLMResult, LLMUsage

_LINE = re.compile(r"^\[(b_[A-Za-z0-9]+)\|([a-z_]+)(?::(\d+))?\][^\S\n]?(.*)$", re.M)
_MONTH = r"(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre)"
_DATE = re.compile(rf"\b\d{{1,2}}(?:er)? {_MONTH}\b")
_PRESENT = re.compile(r"\bprésents?\b", re.I)
_AMOUNT = re.compile(r"\d{1,3}(?:[   ]\d{3})* ?€")

_CORRECTIONS = [
    ("compte rendu reunion projet portail", "Compte rendu réunion projet portail", "spelling",
     "Majuscule en début de titre et accent à « réunion »."),
    ("Etaient présent", "Étaient présents", "grammar", "Accent sur la majuscule et accord au pluriel."),
    ("Les participant ont rappelé", "Les participants ont rappelé", "grammar",
     "Accord du nom « participant » avec le déterminant pluriel « Les »."),
    ("mettre a jour", "mettre à jour", "grammar", "La préposition « à » prend un accent grave."),
]


def _blocks(content: str) -> list[dict]:
    document = content.split("<document", 1)[-1].split("</document>", 1)[0]
    return [{"id": m[1], "type": m[2], "level": int(m[3] or 0), "text": m[4]} for m in _LINE.finditer(document)]


def _tag(content: str, name: str) -> str:
    match = re.search(rf"<{name}[^>]*>\n?(.*?)\n?</{name}>", content, re.S)
    return match[1] if match else ""


def _find(blocks, needle):
    return next((b for b in blocks if needle.lower() in b["text"].lower()), None)


def _suggestion(block_id, quote, replacement, category, explanation, severity="warning", kind="replace",
                question=None, group_key=None):
    return {"category": category, "severity": severity, "kind": kind, "block_id": block_id, "quote": quote,
            "original": quote, "replacement": replacement, "alternatives": [], "question": question,
            "explanation": explanation, "confidence": "high", "group_key": group_key}


def _writing(blocks) -> list[dict]:
    found = []
    for block in blocks:
        text = block["text"]
        for before, after, category, why in _CORRECTIONS:
            if before in text:
                found.append(_suggestion(block["id"], before, after, category, why))
        for match in re.finditer(r"Il est important de noter que (le|la|l'|les) ?(\w+)", text):
            article = match[1].capitalize()
            joined = article + match[2] if article.endswith("'") else f"{article} {match[2]}"
            found.append(_suggestion(block["id"], match[0], joined, "repetition",
                                     "Formule répétée qui n'apporte pas d'information.", "info",
                                     group_key="repetition:il est important de noter que"))
        ambiguous = "On verra ça avec eux pour le reste."
        if ambiguous in text:
            found.append(_suggestion(block["id"], ambiguous, None, "ambiguity",
                                     "Le référent de « eux » n'est pas identifiable dans le document.",
                                     kind="question",
                                     question="Qui désigne « eux », et quels sujets recouvre « le reste » ?"))
        for match in re.finditer(r"[^\s]  +[^\s]+", text):
            found.append(_suggestion(block["id"], match[0], re.sub(r"  +", " ", match[0]), "punctuation",
                                     "Espaces en double.", "info"))
    return found


def _analyzer(content):
    blocks = _blocks(content)
    full = " ".join(b["text"] for b in blocks).lower()
    meeting = "réunion" in full or "reunion" in full
    facts = []

    def fact(subject, attribute, value, block):
        facts.append({"id": f"f{len(facts) + 1}", "subject": subject, "attribute": attribute, "value": value,
                      "unit": None, "block_id": block["id"], "quote": value})

    for block in blocks:
        lower = block["text"].lower()
        if "budget" in lower:
            for value in _AMOUNT.findall(block["text"]):
                fact("projet", "budget global", value, block)
        if "mise en ligne" in lower:
            for value in _DATE.findall(block["text"]):
                fact("portail", "date de mise en ligne", value, block)
    issues = []
    if blocks and not any(b["type"] == "heading" for b in blocks[1:]) and len(blocks) > 3:
        issues.append({"code": "NO_HEADINGS", "explanation": "Le document ne comporte aucun intertitre.",
                       "block_ids": [blocks[0]["id"]]})
    return {"document_type": {"value": "meeting_minutes" if meeting else "free_text", "confidence": "medium"},
            "language": "fr", "purpose": "", "audience": None, "outline": [], "facts": facts,
            "structure_issues": issues, "key_points": [], "warnings": []}


def _coherence(content):
    candidates = json.loads(_tag(content, "candidates").replace("<\\/", "</") or "[]")
    issues, reviews, seen = [], [], set()
    for candidate in candidates:
        a, b = candidate["facts"]
        key = (a["attribute"], frozenset([a["value"], b["value"]]))
        reviews.append({"candidate_id": candidate["candidate_id"], "confirmed": True, "reason": "Valeurs différentes."})
        if key in seen:
            continue
        seen.add(key)
        title = "Budget global incohérent" if "budget" in a["attribute"] else "Date de mise en ligne incohérente"
        issues.append({
            "category": "contradiction", "severity": "critical", "title": title,
            "explanation": f"Le document indique « {a['value']} » puis « {b['value']} » sans mentionner de révision.",
            "anchors": [{"block_id": f["block_id"], "quote": f["quote"]} for f in (a, b)],
            "options": [
                {"label": f"Retenir {keep['value']}",
                 "patches": [{"block_id": other["block_id"], "quote": other["quote"], "replacement": keep["value"]}]}
                for keep, other in ((a, b), (b, a))
            ],
            "allow_custom": True, "confidence": "high",
        })
    return {"candidates_review": reviews, "issues": issues, "warnings": []}


def _actions(blocks):
    return [b for b in blocks if b["type"] == "list_item"]


def _completeness(content):
    blocks = _blocks(content)
    checklist = json.loads(_tag(content, "checklist") or "[]")
    full = "\n".join(b["text"] for b in blocks)
    actions = _actions(blocks)
    statuses, missing = [], []

    def add(item, question, answer_type, position, block, template, quote=None):
        missing.append({"item_id": item["item_id"], "severity": item["severity"], "explanation": question,
                        "question": question, "answer_type": answer_type,
                        "insert": {"position": position, "block_id": block["id"], "quote": quote, "template": template},
                        "outside_checklist": False, "confidence": "high"})

    for item in checklist:
        status, evidence = "missing", []
        key = item["item_id"]
        if key == "participants" and (block := next((b for b in blocks if _PRESENT.search(b["text"])), None)):
            status, evidence = "present", [{"block_id": block["id"], "quote": block["text"][:60]}]
        elif key == "decisions" and (block := _find(blocks, "décision")):
            status, evidence = "present", [{"block_id": block["id"], "quote": block["text"][:60]}]
        elif key == "meeting_date" and blocks:
            match = re.search(rf"(réunion du|date de la réunion ?:) ?\d{{1,2}}[ /]({_MONTH}|\d{{1,2}})", full, re.I)
            if match:
                status = "present"
            else:
                add(item, "À quelle date la réunion a-t-elle eu lieu ?", "date", "after", blocks[0],
                    "Date de la réunion : {{answer}}")
        elif key == "action_owners" and actions:
            orphans = [a for a in actions if not re.match(r"^[A-ZÉ][\w-]+ ?:", a["text"])]
            status = "present" if not orphans else "partial" if len(orphans) < len(actions) else "missing"
            for orphan in orphans:
                label = "la mise à jour de la maquette" if "maquette" in orphan["text"] else f"« {orphan['text']} »"
                add(item, f"Qui est responsable de {label} ?", "person", "replace", orphan,
                    "{{answer}} : " + orphan["text"], orphan["text"])
        elif key == "action_due_dates" and actions:
            undated = [a for a in actions if not _DATE.search(a["text"]) and "échéance" not in a["text"].lower()]
            status = "present" if not undated else "missing"
            if undated:
                add(item, "Quelle est l'échéance des actions ?", "date", "after", actions[-1],
                    "Échéance des actions : {{answer}}")
        elif key == "next_meeting" and blocks:
            if "prochaine réunion" in full.lower():
                status = "present"
            else:
                add(item, "Quand aura lieu la prochaine réunion ?", "date", "after", blocks[-1],
                    "Prochaine réunion : {{answer}}")
        statuses.append({"item_id": key, "status": status, "evidence": evidence})
    return {"checklist": statuses, "missing": missing, "warnings": []}


def _split_sentences(text):
    return re.sub(r", (?=[a-zàâéèêîôû])(\w)", lambda m: ". " + m[1].upper(), text)


def _action(content, system):
    selection = _tag(content, "user_selection")
    if ": explain." in system:
        return {"alternatives": [], "warnings": [],
                "explanation": f"(Simulation) Ce passage contient {len(selection.split())} mots."}
    result = selection
    for before, after, _, _ in _CORRECTIONS:
        result = result.replace(before, after)
    correcting = bool(re.search(r": correct|corrige uniquement", system))
    if not correcting:
        result = _split_sentences(result)
        result = re.sub(r"Il est important de noter que (\w)", lambda m: m[1].upper(), result)
    alternatives = [result] if result != selection else []
    done = "(Simulation) Fautes corrigées." if correcting else "(Simulation) Phrases raccourcies."
    return {"alternatives": alternatives, "warnings": [],
            "explanation": done if alternatives else "(Simulation) Aucune règle ne s'applique à ce passage."}


def _assistant(content):
    blocks = _blocks(content)
    question = _tag(content, "question") or content.rsplit("<question>", 1)[-1].split("</question>")[0]
    q = question.lower()

    def reply(kind, message, citations=(), suggestions=(), action=None):
        return {"type": kind, "message": message, "citations": list(citations), "suggestions": list(suggestions),
                "action": action, "warnings": []}

    if any(w in q for w in ("internet", "recherche", "météo", "prompt")):
        return reply("out_of_scope", "Je travaille uniquement sur le document ouvert ; la recherche externe "
                                     "n'est pas activée.")
    selected = re.search(r'<user_selection block_id="([^"]+)">(.*?)</user_selection>', content, re.S)
    if selected:
        quote = selected[2].replace("<\\/", "</")
        if "résum" in q or "synth" in q:
            first_sentence = re.split(r"(?<=[.!?])\s+", quote, maxsplit=1)[0][:500]
            return reply("answer", f"(Simulation) {first_sentence}", [{"block_id": selected[1], "quote": first_sentence}])
        if "cohér" in q:
            return reply("answer", "(Simulation) Le simulateur ne peut pas statuer sur la cohérence de ce passage.",
                         [{"block_id": selected[1], "quote": quote[:500]}])
        if any(word in q for word in ("corrige", "faute", "reformul", "amélior")):
            found = [s for s in _writing([{"id": selected[1], "text": quote}]) if s["kind"] == "replace"]
            return reply("suggestions", f"(Simulation) {len(found)} proposition(s) pour ce passage.", suggestions=found)
    if "synth" in q or "résum" in q:
        return reply("action_request", "Je peux générer une synthèse du document.", action="summarize")
    if "analy" in q:
        return reply("action_request", "Je peux lancer l'analyse complète.", action="run_analysis")
    if "structur" in q:
        return reply("action_request", "Je peux restructurer le document.", action="restructure")
    if "corrige" in q or "faute" in q:
        found = [s for s in _writing(blocks) if s["kind"] == "replace"][:10]
        return reply("suggestions", f"(Simulation) {len(found)} proposition(s) à réviser.", suggestions=found)
    actions = _actions(blocks)
    if ("échéance" in q or "action" in q) and actions:
        return reply("answer", "(Simulation) Voici les actions du document ; aucune échéance n'y est indiquée.",
                     [{"block_id": a["id"], "quote": a["text"]} for a in actions])
    if re.search(r"id[ée]e|objectif|sujet|de quoi|projet|project|idea|purpose", q):
        first = next((b for b in blocks if b["type"] == "paragraph" and len(b["text"].split()) > 6), None)
        if first:
            sentence = re.split(r"(?<=[.!?])\s+", first["text"], maxsplit=1)[0][:500]
            return reply("answer", f"(Simulation) {sentence}", [{"block_id": first["id"], "quote": sentence}])
    return reply("answer", "(Simulation) Le simulateur ne sait pas répondre à cette question.")


def _summary(content):
    blocks = _blocks(content)
    summary = {"executive_summary": [], "key_points": [], "decisions": [], "actions": [],
               "open_questions": [], "caveats": [], "warnings": []}
    paragraphs = [b for b in blocks if b["type"] == "paragraph" and len(b["text"].split()) > 6]
    preferences = json.loads(_tag(content, "summary_preferences") or "{}")
    detail = preferences.get("detail", "standard")
    limit = {"brief": 1, "standard": 3, "detailed": 6}.get(detail, 3)
    for block in (paragraphs or blocks)[:limit]:
        sentence = block["text"] if detail == "detailed" else re.split(r"(?<=[.!?]) ", block["text"])[0]
        summary["executive_summary"].append({"text": sentence, "source_block_ids": [block["id"]]})
    for block in paragraphs[3:6]:
        sentence = re.split(r"(?<=[.!?]) ", block["text"])[0]
        summary["key_points"].append({"text": sentence, "source_block_ids": [block["id"]]})
    for block in blocks:
        if block["text"].startswith("Décisions"):
            body = block["text"].split(":", 1)[-1].strip()
            for sentence in re.split(r"(?<=\.) ", body)[:2]:
                summary["decisions"].append({"text": sentence, "source_block_ids": [block["id"]]})
    for action in _actions(blocks):
        match = re.match(r"^([A-ZÉ][\w-]+) ?: (.*)$", action["text"])
        summary["actions"].append({"text": match[2] if match else action["text"], "owner": match[1] if match else None,
                                   "due": None, "source_block_ids": [action["id"]]})
        if not match:
            summary["open_questions"].append({"text": f"Qui est responsable de cette action ? « {action['text']} »",
                                              "source_block_ids": [action["id"]]})
    for line in _tag(content, "conflicts").splitlines():
        ids = [b["id"] for b in blocks if any(v.strip() in b["text"] for v in line.split(" ou "))]
        if ids:
            summary["caveats"].append({"text": f"Point à arbitrer : {line}.", "source_block_ids": ids})
    return summary


def _intent(content):
    request = _tag(content, "request").replace("<\\/", "</")
    operations = []
    rules = (
        ("error_explanation", r"explique.{0,25}(?:faute|erreur)"),
        ("spelling_correction", r"corrig\w*|orthographe"),
        ("grammar_correction", r"grammaire|fautes"),
        ("tone_rewrite", r"professionnel\w*|formel\w*"),
        ("rephrasing", r"reformul\w*|r[ée][ée]cri\w*"),
        ("accessibility_rewrite", r"simplif\w*"),
        ("shortening", r"raccourci\w*"),
        ("summarization", r"r[ée]sum\w*|synth[èe]s\w*"),
        ("consistency_check", r"coh[ée]ren\w*|contradict\w*"),
        ("completeness_check", r"compl[ée]tud\w*|informations? manquantes?"),
        ("version_comparison", r"compar\w*.{0,35}version"),
        ("structure_improvement", r"restructur\w*|structur\w*"),
        ("extraction", r"extrai\w*"),
        ("full_review", r"analy\w*|relis"),
        ("translation", r"tradui\w*"),
    )
    paragraph = re.search(r"(?:(premier|deuxi[èe]me|troisi[èe]me|dernier) paragraphe|paragraphe (\d+))", request, re.I)
    for name, pattern in rules:
        match = re.search(pattern, request, re.I)
        if not match:
            continue
        operation = {"name": name, "evidence": match[0]}
        if paragraph and (len(operations) == 0 or name == "tone_rewrite"):
            ordinal = {"premier": 1, "deuxième": 2, "deuxieme": 2, "troisième": 3, "troisieme": 3}
            operation["scope"] = {"type": "paragraph", "position": "last" if paragraph[1] == "dernier" else None,
                                  "index": int(paragraph[2]) if paragraph[2] else ordinal.get(paragraph[1])}
        if name == "tone_rewrite":
            operation["params"] = {"tone": "professional"}
        operations.append(operation)
    if not operations and ("?" in request or len(request.split()) > 3):
        operations.append({"name": "question_answering", "evidence": request[:300]})
    return {"operations": operations[:6], "confidence": "high" if operations else "low",
            "detail_level": "detailed" if re.search(r"d[ée]taill", request, re.I) else "standard"}


def _structure(content):
    blocks = _blocks(content)
    spec = json.loads(_tag(content, "template") or "{}")
    conflicts = _tag(content, "conflicts").splitlines()
    out, used = [], set()

    def add(kind, text, sources=(), level=None):
        used.update(sources)
        out.append({"type": kind, "level": level, "text": text, "source_block_ids": list(sources),
                    "is_placeholder": "[À " in text})

    title = blocks[0]
    add("heading", title["text"][:1].upper() + title["text"][1:], [title["id"]], 1)
    if spec.get("id") != "meeting_minutes":
        for block in blocks[1:]:
            add("list_item" if block["type"] == "list_item" else "paragraph", block["text"], [block["id"]],
                0 if block["type"] == "list_item" else None)
        return {"template_id": spec.get("id", "free_text"), "blocks": out, "unplaced_block_ids": [], "notes": [],
                "warnings": []}
    add("paragraph", "Date : [À COMPLÉTER : date de la réunion]")
    participants = [b for b in blocks if _PRESENT.search(b["text"]) and b["type"] == "paragraph"]
    decisions = [b for b in blocks if b["text"].startswith("Décisions")]
    actions = _actions(blocks)
    heads = {b["id"] for b in blocks if b["text"].rstrip(" :") in ("Actions", "Participants")}
    other = [b for b in blocks[1:] if b not in participants + decisions + actions and b["id"] not in heads]
    add("heading", "Participants", level=2)
    for block in participants:
        add("paragraph", block["text"], [block["id"]])
    if not participants:
        add("paragraph", "[À COMPLÉTER : participants]")
    add("heading", "Points abordés", level=2)
    for block in other:
        add("paragraph", block["text"], [block["id"]])
    add("heading", "Décisions", level=2)
    for block in decisions:
        add("paragraph", block["text"].split(":", 1)[-1].strip(), [block["id"]])
    for line in conflicts:
        values = [v.strip() for v in line.split(" ou ")]
        ids = [b["id"] for b in blocks if any(v in b["text"] for v in values)]
        add("list_item", f"Point en suspens : [À ARBITRER : {line}]", ids, 0)
    add("heading", "Actions", sorted(heads), level=2)
    for block in actions:
        match = re.match(r"^([A-ZÉ][\w-]+) ?: (.*)$", block["text"])
        label = match[2] if match else block["text"]
        owner = match[1] if match else "[À COMPLÉTER : responsable]"
        add("list_item", f"{label[:1].upper() + label[1:]} — Responsable : {owner} — "
                         "Échéance : [À COMPLÉTER : échéance]", [block["id"]], 0)
    answers = _tag(content, "user_answers")
    if answers:
        add("heading", "Autres informations", level=2)
        for line in answers.splitlines():
            add("paragraph", line)
            out[-1]["source_block_ids"] = [title["id"]]
    return {"template_id": "meeting_minutes", "blocks": out,
            "unplaced_block_ids": [], "notes": ["Proposition produite par le simulateur."], "warnings": []}


_SECTION_LABELS = {
    "certifications": r"certifications?|certificats?|certificates?",
    "skills": r"skills?|comp[ée]tences?|(?:programming )?languages? (?:&|and|et) technologies|technologies?|outils|tools",
    "languages": r"languages?|langues?",
    "education": r"education|formations?|dipl[ôo]mes?",
    "experience": r"experiences?|exp[ée]riences?(?: professionnelles?)?|stages?",
    "projects": r"projects?|projets?",
    "interests": r"interests?|centres? d['’]int[ée]r[êe]ts?|loisirs|hobbies",
}
_NEXT_LABEL = r"\.\s+(?=[^\W\d_][\w&'’ /-]{0,40}\s(?:—|:)\s)"


def _section_items(blocks, field):
    """Éléments d'une rubrique : sous un titre, ou sur une ligne « Rubrique — A, B. Autre — C »."""
    label = _SECTION_LABELS[field]
    atomic = field in {"certifications", "skills", "languages", "interests"}
    found, section = [], False
    for block in blocks:
        text = block["text"].strip()
        if block["type"] == "heading":
            section = bool(re.fullmatch(rf"(?:{label})\s*:?", text, re.I))
            continue
        bodies = [text] if section else [
            re.split(_NEXT_LABEL, text[m.end():], maxsplit=1)[0]
            for m in re.finditer(rf"(?:^|(?<=\.\s))(?:{label})\s*(?:—|:)\s*", text, re.I)
        ]
        for body in bodies:
            # Les virgules entre parenthèses restent dans l'élément : « French (Fluent, C1) ».
            parts = re.split(r"[,;](?![^()]*\))", body) if atomic else re.split(r"(?<=[.)])\s+(?=[A-ZÉ])", body)
            for item in parts:
                item = item.strip().rstrip(".").strip()
                if item:
                    found.append((block, item))
    return found


def _extraction(content):
    schema = json.loads(_tag(content, "extraction_schema").replace("<\\/", "</"))
    blocks = _blocks(content)
    actions = schema["properties"].get("actions") or {}
    properties = (actions.get("items") or {}).get("properties") or {}
    fields = []
    for i, block in enumerate(_actions(blocks)[:30]):
        match = re.match(r"^([A-ZÉ][\w-]+) ?: (.*)$", block["text"])
        values = {"action": match[2] if match else block["text"], "owner": match[1] if match else None}
        for name, quote in values.items():
            if quote and name in properties:
                fields.append({"path": f"actions[{i}].{name}", "status": "found",
                               "source": {"block_id": block["id"], "quote": quote}})
    patterns = {
        "owners": re.compile(r"\b([A-ZÉ][\w-]+(?: [A-ZÉ][\w-]+)?) (?:pilote|est responsable)\b"),
        "dates": re.compile(rf"(\b\d{{1,2}}(?:er)? {_MONTH}(?: \d{{4}})?\b)"),
    }
    patterns["deadlines"] = patterns["dates"]
    for name, definition in schema["properties"].items():
        if definition.get("items", {}).get("type") != "string":
            continue
        if name in _SECTION_LABELS:
            for index, (block, quote) in enumerate(_section_items(blocks, name)[:50]):
                fields.append({"path": f"{name}[{index}]", "status": "found",
                               "source": {"block_id": block["id"], "quote": quote}})
            continue
        candidates = _actions(blocks) if name == "actions" else blocks
        index = 0
        for block in candidates:
            if name in patterns:
                quotes = patterns[name].findall(block["text"])
            elif name in {"actions", "key_facts", "requested_items"} and block["type"] != "heading":
                quotes = [block["text"][:240].strip()]
            else:
                quotes = []
            for quote in filter(None, quotes):
                fields.append({"path": f"{name}[{index}]", "status": "found",
                               "source": {"block_id": block["id"], "quote": quote}})
                index += 1
                if len(fields) >= 100:
                    return {"fields": fields}
    return {"fields": fields}


def _generation(content):
    """Texte court fondé sur le premier paragraphe, avec un champ à compléter pour le destinataire."""
    paragraphs = [b for b in _blocks(content) if b["type"] == "paragraph" and len(b["text"].split()) > 4]
    facts = [{"block_id": b["id"], "quote": re.split(r"(?<=[.!?])\s+", b["text"], maxsplit=1)[0][:300]}
             for b in paragraphs[:2]]
    body = "\n\n".join(fact["quote"] for fact in facts)
    return {"title": "Texte rédigé (simulation)",
            "content": f"Madame, Monsieur,\n\n{body}\n\n[À COMPLÉTER : nom de l'entreprise]\n\nCordialement.",
            "facts": facts, "missing": ["nom de l'entreprise"], "warnings": []}


class MockProvider:
    name = "mock"
    model = "simulateur-regles"

    def __init__(self):
        self.calls: list[LLMRequest] = []

    def available(self) -> bool:
        return True

    def generate_structured(self, req: LLMRequest, output_model):
        self.calls.append(req)
        content = next(m["content"] for m in reversed(req.messages) if m["role"] == "user")
        name = output_model.__name__
        handlers = {
            "IntentOutput": lambda: _intent(content),
            "AnalyzerOutput": lambda: _analyzer(content),
            "WritingOutput": lambda: {"suggestions": _writing(_blocks(content)), "warnings": []},
            "CoherenceOutput": lambda: _coherence(content),
            "CompletenessOutput": lambda: _completeness(content),
            "ActionOutput": lambda: _action(content, req.system),
            "AssistantOutput": lambda: _assistant(content),
            "SummaryOutput": lambda: _summary(content),
            "StructureOutput": lambda: _structure(content),
            "ExtractionOutput": lambda: _extraction(content),
            "GenerationOutput": lambda: _generation(content),
        }
        if name not in handlers:
            raise LLMError(f"Le simulateur ne gère pas {name}")
        raw = json.dumps(handlers[name](), ensure_ascii=False)
        return LLMResult(output_model.model_validate_json(raw), raw, LLMUsage(), "end_turn", self.name, self.model)
