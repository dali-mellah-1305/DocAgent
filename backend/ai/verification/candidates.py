"""Pré-contrôle déterministe des contradictions : oriente l'agent, ne produit jamais seul une suggestion."""

import re

from ai.verification.entities import fold


def _key_words(fact: dict) -> set[str]:
    return set(re.findall(r"\w+", fold(f"{fact['subject']} {fact['attribute']}")))


def _value(fact: dict) -> str:
    return re.sub(r"[\s\u00a0\u202f]", "", fold(f"{fact['value']}{fact.get('unit') or ''}"))


def contradiction_candidates(facts: list[dict]) -> list[dict]:
    candidates = []
    for i, a in enumerate(facts):
        for b in facts[i + 1:]:
            wa, wb = _key_words(a), _key_words(b)
            if not wa or not wb or len(wa & wb) / len(wa | wb) < 0.5:
                continue
            if _value(a) != _value(b):
                candidates.append({"candidate_id": f"c{len(candidates) + 1}", "facts": [a, b]})
    return candidates
