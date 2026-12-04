"""Détection FR / EN par mots vides (confirmée ensuite par l'Analyzer)."""

import re

_FR = {"le", "la", "les", "des", "de", "du", "et", "est", "une", "un", "pour", "dans", "que", "qui", "sur", "avec",
       "nous", "sont", "pas", "au", "aux", "ce", "cette", "il", "elle", "on"}
_EN = {"the", "and", "of", "to", "is", "in", "for", "that", "with", "are", "this", "it", "was", "be", "we", "on",
       "not", "will", "has", "have", "an"}


def detect_language(text: str) -> str | None:
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ]+", text.lower())[:2000]
    fr = sum(w in _FR for w in words)
    en = sum(w in _EN for w in words)
    if fr == en:
        return None
    return "fr" if fr > en else "en"
