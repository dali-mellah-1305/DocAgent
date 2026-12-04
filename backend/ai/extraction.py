




"""Extraction de champs à partir de citations vérifiées."""

import json
import re
import unicodedata
from collections import Counter

from ai.agents.base import run_agent, trace
from ai.config import SYNC_TIMEOUT_S
from ai.context import RenderedDocument, escape
from ai.drafts import Verifier
from ai.orchestrator import AgentFailure
from ai.schemas import ExtractionOutput
from ai.templates_loader import get_template
from ai.verification.anchors import normalize

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]{0,63}")
_SCALARS = {"string", "integer", "number", "boolean"}
MAX_FIELDS = 100
MAX_ROWS = 50
# Accepte les abréviations courantes : « certif », « certifs », « certs ».
CERTIFICATIONS = r"(?:certif(?:s|ications?|icats?|icates?)?|certs?|accreditations?)"
# Demande générale : seuls ces mots autorisent le repli sur tous les champs du modèle.
GENERIC_REQUEST = r"\b(?:informations?|infos?|champs?|donnees|details?|elements?|tout|toutes|extraction|fields?|data)\b"
ONE_ITEM = ("Une entrée par élément, copiée mot pour mot avec ses précisions entre parenthèses, "
            "sans nom de personne ni coordonnées.")
REQUEST_FIELDS = (
    ("certifications", rf"\b{CERTIFICATIONS}\b",
     "Intitulé exact d'une certification ou d'un certificat obtenu, avec l'organisme s'il est indiqué. " + ONE_ITEM),
    ("skills", r"\b(?:competences?|skills?|savoir[- ]faire|technologies?|outils|tools|stack|"
               r"langages?(?: de programmation)?|programming languages?)\b",
     "Compétence, technologie, langage de programmation ou outil explicitement cité. " + ONE_ITEM),
    ("languages", r"\b(?:langues?(?: parlees?)?|spoken languages?|(?<!programming )languages?)\b",
     "Langue parlée, avec son niveau lorsqu'il est indiqué. " + ONE_ITEM),
    ("education", r"\b(?:formations?|diplomes?|etudes|education|degrees?|cursus|scolarite)\b",
     "Diplôme ou formation suivie, avec l'établissement et les dates lorsqu'ils sont indiqués. " + ONE_ITEM),
    ("experience", r"\b(?:experiences?(?: professionnelles?)?|stages?|postes?|emplois?|internships?|jobs?)\b",
     "Expérience professionnelle ou stage : poste, organisation et dates lorsqu'ils sont indiqués. " + ONE_ITEM),
    ("projects", r"\b(?:projets|projects)\b", "Projet réalisé et nommé dans le document. " + ONE_ITEM),
    ("interests", r"\b(?:centres? d['’ ]?interets?|interets|loisirs|hobbies|interests)\b",
     "Centre d'intérêt ou loisir explicitement cité. " + ONE_ITEM),
    ("contacts", r"\b(?:coordonnees|contacts?|e-?mails?|courriels?|telephones?|phones?|adresses?|liens?|links?|"
                 r"profils?(?: en ligne)?|linkedin|github|urls?|sites? web|websites?)\b",
     "Coordonnée explicite : e-mail, téléphone, adresse ou profil en ligne. Une coordonnée par entrée."),
    ("owners",r"\b(?:responsables?|proprietaires?|owners?|assignees?)\b", "Noms des responsables explicites d'une action ou d'un livrable"),
    ("deadlines", r"\b(?:echeance\w*|delai\w*|deadline\w*|date\w* (?:de livraison|limite))\b",
     "Dates limites et dates explicites de livraison, avec l'année lorsqu'elle figure dans le texte"),
    ("dates", r"\bdates?\b", "Dates explicitement mentionnées"),
    ("people", r"\b(?:personnes?|noms?|participants?|people)\b", "Noms des personnes mentionnées"),
    ("amounts", r"\b(?:montants?|budgets?|couts?|totaux?|amounts?)\b", "Montants avec leurs unités telles qu'indiquées"),
    ("actions", r"\b(?:actions?|taches?|tasks?)\b", "Actions explicitement prévues"),
    ("decisions", r"\b(?:decisions?|arbitrages?)\b", "Décisions prises dans le document"),
)
# Sujets reconnus, réutilisés par la route rapide de l'analyseur d'intention.
SUBJECTS = "|".join(f"(?:{pattern})" for _, pattern, _ in REQUEST_FIELDS)
_LIST_SUBJECTS = "|".join(f"(?:{pattern})" for key, pattern, _ in REQUEST_FIELDS
                          if key not in {"people", "owners", "dates", "deadlines", "amounts"})
# Listes d'éléments courts : une ligne « A, B, C » renvoyée d'un bloc est découpée en entrées.
ATOMIC_LISTS = {"certifications", "skills", "languages", "interests"}
# Champs qui ne doivent jamais recevoir de coordonnées.
NO_CONTACT = ATOMIC_LISTS | {"education", "experience", "projects", "requested_items"}
_CONTACT_VALUE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|https?://|\bwww\.|(?:\+|\b00)\d[\d .-]{6,}\d|\b\d{2}(?:[ .]\d{2}){4}\b")
_LABEL = re.compile(r"^[^\W\d_][\w&'’ /-]{0,60}?\s*(?:—|:|\s-\s)\s*")
_ASK = re.compile(
    r"^(?:(?:extrai\w*|extract\w*|donne\w*|montre\w*|affiche\w*|liste\w*|cite\w*|recupere\w*|trouve\w*|sors|"
    r"give|show|list|get)(?:[- ]?(?:moi|me|nous))? )?(?:(?:seulement|uniquement|exclusivement|juste|only) )?"
    r"(?:(?:les|la|le|l['’]|des|ses|mes|ces|the) ?)?"
)


def validate_schema(schema: dict, depth: int = 0) -> int:
    """Sous-ensemble simple de JSON Schema, sans références ni combinaisons."""
    if not isinstance(schema, dict):
        raise ValueError("Chaque champ doit définir un type.")
    kind = schema.get("type")
    if not isinstance(kind, str) or (depth == 0 and kind != "object"):
        raise ValueError("Le schéma doit décrire un objet avec des types explicites.")
    supported = {"object": {"properties", "required", "additionalProperties"}, "array": {"items"}}
    if kind not in (_SCALARS | supported.keys()) or depth > 3:
        raise ValueError("Type non pris en charge ou schéma trop profond (maximum : 3).")
    if set(schema) - ({"type", "description"} | supported.get(kind, set())):
        raise ValueError("Le schéma contient des contraintes non prises en charge.")
    if "description" in schema and (not isinstance(schema["description"], str) or len(schema["description"]) > 240):
        raise ValueError("Une description doit être une chaîne de 240 caractères au plus.")
    if kind == "object":
        props = schema.get("properties")
        if not isinstance(props, dict) or not 1 <= len(props) <= 20:
            raise ValueError("Un objet doit déclarer entre 1 et 20 propriétés.")
        if "additionalProperties" in schema and schema["additionalProperties"] is not False:
            raise ValueError("Les propriétés supplémentaires doivent être désactivées.")
        required = schema.get("required", [])
        if not isinstance(required, list) or any(not isinstance(k, str) or k not in props for k in required):
            raise ValueError("Les propriétés obligatoires doivent être déclarées dans properties.")
        leaves = 0
        for name, child in props.items():
            if not _NAME.fullmatch(name):
                raise ValueError("Utilisez des noms de champs alphanumériques, avec tirets ou tirets bas.")
            leaves += validate_schema(child, depth + 1)
        if leaves > MAX_FIELDS:
            raise ValueError(f"Le schéma dépasse {MAX_FIELDS} champs.")
        return leaves
    if kind == "array":
        return validate_schema(schema.get("items"), depth + 1)
    return 1


def for_template(template):
    def string(description):
        return {"type": "string", "description": description}

    properties = {c["id"]: string(c["label"]) for c in template.checklist}
    if template.id == "meeting_minutes":
        for key in ("action_owners", "action_due_dates"):
            properties.pop(key, None)
        properties["actions"] = {"type": "array", "items": {"type": "object", "properties": {
            "action": string("Intitulé de l'action"), "owner": string("Responsable"),
            "due": string("Échéance de l'action"),
        }}}
    return {"type": "object", "properties": properties}


def for_request(template_id: str | None, normalized_request: str) -> dict:
    """Choisit des champs utiles même si le document provient d'une saisie libre."""
    target = re.split(r"\b(?:sans|sauf|en excluant)\b", normalized_request, maxsplit=1)[0]
    # « les noms des certifications » demande des certifications, pas des personnes.
    target = re.sub(rf"\b(?:noms?|intitules?|titres?|liste) (?:de |des |du |d['’])(?={_LIST_SUBJECTS})", "", target)
    properties = {key: {"type": "array", "items": {"type": "string", "description": label}}
                  for key, pattern, label in REQUEST_FIELDS if re.search(pattern, target)}
    if "deadlines" in properties:
        properties.pop("dates", None)
    if not properties:
        template = get_template(template_id)
        focused = re.search(r"\b(?:seulement|uniquement|exclusivement|juste|only)\b", normalized_request)
        # Une demande qui nomme un sujet précis ne doit pas renvoyer tous les champs du modèle (nom, contact…).
        if template and template.checklist and not focused and re.search(GENERIC_REQUEST, target):
            return for_template(template)
        # Sujet non répertorié : un seul champ, décrit par les mots mêmes de la demande.
        subject = _ASK.sub("", target).strip(" .!?") or "les informations demandées"
        properties = {"requested_items": {"type": "array", "items": {
            "type": "string", "description": f"Élément du document qui répond exactement à « {subject[:80]} ». {ONE_ITEM}",
        }}}
    return {"type": "object", "properties": properties}


def _typed(quote: str, kind: str):
    if kind == "string":
        return quote
    value = normalize(quote).casefold()
    if kind == "boolean":
        if value in ("vrai", "oui", "true", "yes"):
            return True
        if value in ("faux", "non", "false", "no"):
            return False
        return None
    value = value.replace(",", ".")
    if not re.fullmatch(r"[+-]?(?:[0-9]{1,15}|[0-9]{1,3}(?: [0-9]{3}){1,4})(?:\.[0-9]{1,10})?", value):
        return None
    value = value.replace(" ", "")
    if "." in value:
        return float(value) if kind == "number" else None
    return int(value)


def _field_patterns(schema: dict, prefix: str = ""):
    if schema["type"] == "object":
        for name, child in schema["properties"].items():
            path = f"{prefix}\\.{re.escape(name)}" if prefix else re.escape(name)
            yield from _field_patterns(child, path)
    elif schema["type"] == "array":
        yield from _field_patterns(schema["items"], prefix + r"\[(?:[0-9]|[1-4][0-9])\]")
    else:
        yield prefix


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _entries(quote: str) -> list[str]:
    """« Skills : A, B (x, y), C. Interests — D » donne ["A", "B (x, y)", "C"]."""
    quote = re.split(r"\.\s+(?=[^\W\d_][\w&'’ /-]{0,40}\s(?:—|:)\s)", quote, maxsplit=1)[0]
    label = _LABEL.match(quote)
    if label and re.search(SUBJECTS, _plain(label[0])):
        quote = quote[label.end():]
    parts = (part.strip().rstrip(".").strip() for part in re.split(r"[,;](?![^()]*\))", quote))
    return [part for part in parts if part]


def _clean_lists(items, verifier: Verifier, dropped: Counter) -> list:
    """Une entrée par élément, sans coordonnées ni doublon, puis numérotation contiguë."""
    rows, kept = {}, []
    for item in items:
        match = re.fullmatch(r"([A-Za-z_][\w-]*)\[([0-9]{1,2})\]", item.path)
        if match and match[1] in NO_CONTACT:
            rows.setdefault(match[1], []).append((int(match[2]), item))
        else:
            kept.append(item)
    for root, entries in rows.items():
        seen, index = set(), 0
        for _, item in sorted(entries, key=lambda pair: pair[0]):
            if item.status != "found" or not item.source:
                kept.append(item.model_copy(update={"path": f"{root}[{index}]"}))
                index += 1
                continue
            anchor = verifier.anchor(item.source.block_id, item.source.quote, unique=False, editable=False)
            quotes = _entries(anchor["quote"]) if anchor and root in ATOMIC_LISTS else [item.source.quote]
            for quote in quotes:
                key = _plain(normalize(quote))
                if _CONTACT_VALUE.search(quote):
                    dropped["contact_value"] += 1
                elif key in seen:
                    dropped["duplicate_value"] += 1
                else:
                    kept.append(item.model_copy(update={
                        "path": f"{root}[{index}]", "source": item.source.model_copy(update={"quote": quote}),
                    }))
                    seen.add(key)
                    index += 1
    return kept


def extract(router, doc: RenderedDocument, schema: dict, *, focus: str = "") -> tuple[dict, dict]:
    spec = escape(json.dumps(schema, ensure_ascii=False))
    content = f"{doc.render()}\n<extraction_schema>\n{spec}\n</extraction_schema>"
    if focus:
        content += f"\n<requested_focus>{escape(focus[:500])}</requested_focus>"
    agent = run_agent(router, "extraction", "Structure Agent", ["extraction"],
                      content,
                      doc_language=doc.language, timeout_s=SYNC_TIMEOUT_S, output_model=ExtractionOutput)
    if not agent.ok:
        raise AgentFailure(agent.error_code or "LLM_PROVIDER_ERROR", [trace(agent)])

    candidates = {}
    verifier = Verifier(doc.blocks, doc.language)
    dropped = Counter()
    allowed = re.compile("|".join(_field_patterns(schema)))
    for item in _clean_lists(agent.output.fields, verifier, dropped):
        if not allowed.fullmatch(item.path):
            dropped["unknown_path"] += 1
        elif item.path in candidates:
            dropped["duplicate_path"] += 1
        else:
            candidates[item.path] = item
    fields = []

    def build(spec, path):
        kind = spec["type"]
        if kind == "object":
            return {name: build(child, f"{path}.{name}" if path else name)
                    for name, child in spec["properties"].items()}
        if kind == "array":
            indexed = re.compile(re.escape(path) + r"\[([0-9]{1,2})\](?:\.|\[|$)")
            indexes = {int(match[1]) for name in candidates if (match := indexed.match(name))}
            rows = []
            # N'accepte qu'une séquence contiguë d'entrées proposée par l'agent.
            for index in range(MAX_ROWS):
                if index not in indexes or len(fields) >= MAX_FIELDS:
                    break
                rows.append(build(spec["items"], f"{path}[{index}]"))
            return rows
        source = value = None
        status = "missing"
        item = candidates.pop(path, None)
        if item and item.status == "ambiguous":
            status = "ambiguous"
        elif item and item.status == "found":
            anchor = (verifier.anchor(item.source.block_id, item.source.quote, unique=False, editable=False)
                      if item.source else None)
            value = _typed(anchor["quote"], kind) if anchor else None
            if value is None:
                dropped["unsupported_value"] += 1
            else:
                source = {"block_id": anchor["block_id"], "quote": anchor["quote"]}
                status = "found"
        fields.append({"path": path, "value": value, "status": status, "source": source})
        return value

    data = build(schema, "")
    dropped["unplaced_path"] += len(candidates)
    return {"data": data, "fields": fields}, trace(agent, sum(f["status"] == "found" for f in fields),
                                                    {k: v for k, v in dropped.items() if v})
