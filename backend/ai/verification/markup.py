import re

_TAG = re.compile(r"<\s*/?\s*[a-zA-Z!][^>]*>")
_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
_SCRIPT = re.compile(r"javascript:|data:text/html", re.I)


def adds_markup(replacement: str, original: str) -> bool:
    return any(p.search(replacement) and not p.search(original) for p in (_TAG, _LINK, _SCRIPT))
