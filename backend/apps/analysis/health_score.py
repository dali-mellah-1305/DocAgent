"""Health Score déterministe, formule health_score.v1 (README §11.3). Le LLM ne note jamais."""

import math
import re

from ai.context import block_text, count_words

FORMULA_VERSION = "health_score.v1"
DISCLAIMER = ("Indicateur heuristique calculé à partir de règles et de détections automatiques. "
              "Il ne garantit ni l'exactitude ni la qualité du document.")
WEIGHTS = {"writing_quality": 20, "readability": 15, "structure": 15, "coherence": 20, "completeness": 20,
           "clarity": 10}
LABELS = {"writing_quality": "Qualité rédactionnelle", "readability": "Lisibilité", "structure": "Structure",
          "coherence": "Cohérence", "completeness": "Complétude", "clarity": "Clarté"}
SEVERITY_WEIGHT = {"info": 1, "warning": 3, "critical": 6}
CATEGORIES = {
    "writing_quality": {"spelling", "grammar", "punctuation"},
    "clarity": {"clarity", "ambiguity", "style", "simplification", "tone", "repetition"},
    "coherence": {"contradiction", "inconsistency"},
}
VAGUE_TERMS = {
    "fr": ["rapidement", "prochainement", "bientôt", "certains", "certaines", "plusieurs", "etc.", "éventuellement",
           "on verra", "plutôt", "assez", "quelques"],
    "en": ["soon", "quickly", "some", "several", "etc.", "eventually", "rather", "quite", "a few"],
}
BANDS = [(90, "very_good", "Très bon"), (75, "good", "Bon"), (50, "improvable", "Améliorable"),
         (0, "to_rework", "À retravailler")]


def _clamp(value: float) -> int:
    return int(round(max(0.0, min(100.0, value))))


def _sentences(blocks: list[dict]) -> list[str]:
    parts = []
    for item in blocks:
        if item["type"] in ("code", "table", "heading"):
            continue
        parts += [s for s in re.split(r"(?<=[.!?…])\s+", block_text(item)) if count_words(s)]
    return parts


def _syllables(word: str) -> int:
    """Approximation par groupes de voyelles."""
    word = word.lower()
    groups = len(re.findall(r"[aeiouyàâäéèêëîïôöùûüœ]+", word))
    if groups > 1 and word.endswith(("e", "es")):
        groups -= 1
    return max(1, groups)


def readability(blocks: list[dict], language: str) -> tuple[int, float, float]:
    """(score, indice F, part R des phrases de plus de 25 mots)."""
    sentences = _sentences(blocks)
    words = [w for s in sentences for w in re.findall(r"[^\W\d_]+", s)]
    if not sentences or not words:
        return 100, 100.0, 0.0
    per_sentence = len(words) / len(sentences)
    per_word = sum(_syllables(w) for w in words) / len(words)
    if language == "en":
        index = 206.835 - 1.015 * per_sentence - 84.6 * per_word
    else:  # Kandel et Moles
        index = 207 - 1.015 * per_sentence - 73.6 * per_word
    index = max(0.0, min(100.0, index))
    long_share = sum(count_words(s) > 25 for s in sentences) / len(sentences)
    return _clamp(0.6 * index + 0.4 * 100 * (1 - min(1.0, long_share / 0.5))), index, long_share


def vague_terms(blocks: list[dict], language: str) -> list[dict]:
    found = []
    for item in blocks:
        text = block_text(item).lower()
        for term in VAGUE_TERMS.get(language, VAGUE_TERMS["fr"]):
            if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text):
                found.append({"term": term, "block_id": item["id"]})
    return found


def _factor(label: str, impact: float, ids: list | None = None) -> dict:
    return {"label": label, "impact": int(round(impact)), "suggestion_ids": ids or []}


def _structure(blocks, words, issues):
    factors = []
    has_title = bool(blocks) and blocks[0]["type"] == "heading"
    title = 20 if has_title else 0
    if not has_title:
        factors.append(_factor("Aucun titre en tête de document", -20))
    subheadings = sum(b["type"] == "heading" for b in blocks[1:])
    sectioning = 25.0 if words <= 250 else 25 * min(1.0, subheadings / math.ceil(words / 400))
    if sectioning < 25:
        factors.append(_factor("Peu d'intertitres pour la longueur du document", sectioning - 25))
    paragraphs = [b for b in blocks if b["type"] == "paragraph"]
    share = (sum(count_words(block_text(b)) <= 120 for b in paragraphs) / len(paragraphs)) if paragraphs else 1.0
    length = 20 * share
    if length < 20:
        factors.append(_factor("Paragraphes de plus de 120 mots", length - 20))
    jumps, previous = 0, 0
    for item in blocks:
        if item["type"] == "heading":
            level = item.get("level") or 1
            if previous and level > previous + 1:
                jumps += 1
            previous = level
    hierarchy = max(0, 15 - 5 * jumps)
    if jumps:
        factors.append(_factor("Niveaux de titres sautés", hierarchy - 15))
    organisation = max(0, 20 - 5 * len(issues))
    if issues:
        factors.append(_factor(f"{len(issues)} problème(s) d'organisation relevé(s)", organisation - 20,
                               [s["id"] for s in issues]))
    return _clamp(title + sectioning + length + hierarchy + organisation), factors


def compute(blocks: list[dict], language: str, pending: list[dict], checklist: list | None,
            analyzed: bool) -> dict:
    language = language if language in ("fr", "en") else "fr"
    words = sum(count_words(block_text(b)) for b in blocks)
    per_hundred = max(1.0, words / 100)
    dimensions = []

    def add(key, score, factors, tips=(), applicable=True):
        dimensions.append({"key": key, "label": LABELS[key], "score": score if applicable else None,
                           "weight": WEIGHTS[key], "applicable": applicable, "factors": factors if applicable else [],
                           "tips": list(tips) if applicable else []})

    def of(key):
        return [s for s in pending if s["category"] in CATEGORIES[key]]

    def density(items):
        return sum(SEVERITY_WEIGHT[s["severity"]] for s in items) / per_hundred

    writing = of("writing_quality")
    penalty = 10 * density(writing)
    add("writing_quality", _clamp(100 - penalty),
        [_factor(f"{len(writing)} correction(s) en attente", -min(100, penalty), [s["id"] for s in writing])] if writing else [],
        ["Validez les corrections en lot."] if writing else [], applicable=analyzed)

    score, index, long_share = readability(blocks, language)
    factors = [_factor(f"Indice de lisibilité : {index:.0f}/100", 0)]
    if long_share:
        factors.append(_factor(f"{long_share:.0%} de phrases de plus de 25 mots", -40 * min(1, long_share / 0.5)))
    add("readability", score, factors, ["Raccourcissez les phrases longues."] if long_share else [])

    issues = [s for s in pending if s["category"] == "structure"]
    score, factors = _structure(blocks, words, issues)
    add("structure", score, factors, ["Utilisez « Structurer » avec un modèle."] if score < 80 else [])

    coherence = of("coherence")
    counts = {level: [s for s in coherence if s["severity"] == level] for level in SEVERITY_WEIGHT}
    factors = []
    for level, points, label in (("critical", 30, "critique(s)"), ("warning", 12, "avertissement(s)"),
                                 ("info", 4, "mineure(s)")):
        if counts[level]:
            factors.append(_factor(f"{len(counts[level])} incohérence(s) {label}", -points * len(counts[level]),
                                   [s["id"] for s in counts[level]]))
    add("coherence", _clamp(100 + sum(f["impact"] for f in factors)), factors,
        ["Arbitrez les contradictions."] if coherence else [], applicable=analyzed)

    if analyzed and checklist:
        present = sum(c["status"] == "present" for c in checklist)
        partial = sum(c["status"] == "partial" for c in checklist)
        score = _clamp(100 * (present + 0.5 * partial) / len(checklist))
        factors = [_factor(f"{c['label']} : {'partiel' if c['status'] == 'partial' else 'manquant'}",
                           -(100 / len(checklist)) * (0.5 if c["status"] == "partial" else 1))
                   for c in checklist if c["status"] != "present"]
        add("completeness", score, factors, ["Répondez aux questions de la famille Manques."] if factors else [])
    else:
        add("completeness", None, [], applicable=False)

    clarity = of("clarity")
    vague = vague_terms(blocks, language)
    penalty = 10 * density(clarity)
    vague_penalty = 2 * min(10, len(vague))
    factors = []
    if clarity:
        factors.append(_factor(f"{len(clarity)} point(s) de clarté en attente", -min(100, penalty),
                               [s["id"] for s in clarity]))
    if vague:
        terms = ", ".join(sorted({v["term"] for v in vague}))
        factors.append(_factor(f"Termes vagues : {terms}", -vague_penalty))
    add("clarity", _clamp(100 - penalty - vague_penalty), factors,
        ["Précisez les termes vagues."] if vague else [], applicable=analyzed)

    applicable = [d for d in dimensions if d["applicable"]]
    total = round(sum(d["weight"] * d["score"] for d in applicable) / sum(d["weight"] for d in applicable))
    # Avant toute analyse, un score global serait trompeur : on ne l'affiche pas.
    band, label = next((b, text) for limit, b, text in BANDS if total >= limit)
    return {"global": total if analyzed else None, "band": band if analyzed else None,
            "label": label if analyzed else "Analyse non effectuée", "analyzed": analyzed,
            "formula_version": FORMULA_VERSION, "dimensions": dimensions, "disclaimer": DISCLAIMER}
