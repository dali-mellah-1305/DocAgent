"""Contrôle déterministe des entités : nombres, dates, e-mails, URL, noms propres (README §23.3)."""

import re
import unicodedata

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_NUMBER = re.compile(r"\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)?")
_MONTHS = ("janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre", "octobre",
           "novembre", "decembre", "january", "february", "march", "april", "june", "july", "august",
           "september", "october", "november", "december")
_WEEKDAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche", "monday", "tuesday",
             "wednesday", "thursday", "friday", "saturday", "sunday")
_WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


def _numbers(text: str) -> set[str]:
    return {re.sub(r"[ \u00a0\u202f]", "", m).replace(",", ".") for m in _NUMBER.findall(text)}


def hard_entities(text: str) -> set[str]:
    """Nombres, mois, jours, e-mails, URL, symboles de devise."""
    found = {f"num:{n}" for n in _numbers(text)}
    found |= {f"email:{m.lower()}" for m in _EMAIL.findall(text)}
    found |= {f"url:{m.rstrip('.,;)').lower()}" for m in _URL.findall(text)}
    words = set(_WORD.findall(fold(text)))
    # « mars » et « mai » sont ambigus mais restent des mots du document : sans risque pour la comparaison.
    found |= {f"date:{w}" for w in words if w in _MONTHS or w in _WEEKDAYS}
    found |= {f"cur:{c}" for c in "€$£%" if c in text}
    return found


def vocabulary(text: str) -> set[str]:
    words = set()
    for word in _WORD.findall(fold(text)):
        words.add(word)
        words.update(word.split("-"))
    return words


def proper_nouns(text: str) -> set[str]:
    """Mots capitalisés qui ne sont pas en début de phrase (heuristique)."""
    found = set()
    for match in _WORD.finditer(text):
        word = match.group()
        if not word[0].isupper() or len(word) < 2:
            continue
        before = text[: match.start()].rstrip(" \u00a0\"«»([")
        if not before or before[-1] in ".!?:\n•-—–/|[":
            continue
        if before[-1] in "'’" and len(before) >= 2 and before[-2].lower() in "ld":
            pass  # « l'Équipe » : on vérifie le nom
        found.add(word)
    return found


def new_entities(candidate: str, allowed: str) -> list[str]:
    """Entités présentes dans `candidate` et absentes des sources autorisées."""
    missing = sorted(e.split(":", 1)[1] for e in hard_entities(candidate) - hard_entities(allowed))
    known = vocabulary(allowed)
    missing += sorted(n for n in proper_nouns(candidate) if not all(p in known for p in fold(n).split("-")))
    return missing


def lost_entities(original: str, replacement: str) -> list[str]:
    """Nombres, dates, e-mails et URL de l'original absents du remplacement."""
    lost = {e for e in hard_entities(original) - hard_entities(replacement) if not e.startswith("cur:")}
    return sorted(e.split(":", 1)[1] for e in lost)
