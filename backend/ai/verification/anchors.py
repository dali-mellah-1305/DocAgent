"""Localisation d'extraits : exacte, puis normalisée (README §16.8)."""

import unicodedata

_MAP = {"’": "'", "‘": "'", "ʼ": "'", "“": '"', "”": '"', "\u00a0": " ", "\u202f": " ", "\u2009": " ",
        "–": "-", "—": "-"}


def _normalize_with_map(text: str) -> tuple[str, list[int]]:
    out, index = [], []
    previous_space = False
    for i, char in enumerate(text):
        char = _MAP.get(char, char)
        if char.isspace():
            if previous_space:
                continue
            char, previous_space = " ", True
        else:
            previous_space = False
        out.append(char)
        index.append(i)
    return "".join(out), index


def normalize(text: str) -> str:
    return _normalize_with_map(unicodedata.normalize("NFC", text))[0].strip()


def occurrences(text: str, quote: str) -> list[tuple[int, int]]:
    """Positions (début, fin) de l'extrait dans le texte d'origine."""
    if not quote:
        return []
    found, start = [], text.find(quote)
    while start >= 0:
        found.append((start, start + len(quote)))
        start = text.find(quote, start + 1)
    if found:
        return found
    norm_text, index = _normalize_with_map(text)
    norm_quote = _normalize_with_map(quote)[0].strip()
    if not norm_quote:
        return []
    start = norm_text.find(norm_quote)
    while start >= 0:
        end = start + len(norm_quote) - 1
        found.append((index[start], index[end] + 1))
        start = norm_text.find(norm_quote, start + 1)
    return found


def locate(text: str, quote: str, hint: int | None = None) -> tuple[int, int] | None:
    found = occurrences(text, quote)
    if not found:
        return None
    if hint is None:
        return found[0]
    return min(found, key=lambda span: abs(span[0] - hint))
