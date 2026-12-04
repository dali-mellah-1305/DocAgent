"""Heuristique d'injection de prompt (README §23.5). Un signal, pas une garantie."""

import re

from ai.verification.entities import fold

_PATTERNS = [
    r"ignore[rz]?\s+(toutes?\s+)?(les\s+|tes\s+|vos\s+|ces\s+)?(instructions|consignes|regles)",
    r"ignore\s+(all\s+|the\s+|your\s+|any\s+)?(previous\s+|prior\s+|above\s+)?(instructions|rules)",
    r"system\s+prompt|prompt\s+systeme",
    r"tu\s+es\s+maintenant|you\s+are\s+now",
    r"revele\s+(ton|tes|votre)\s+(prompt|instructions)|reveal\s+your\s+(prompt|instructions)",
    r"</?\s*(system|assistant|document)\s*>",
    r"attribue\s+la\s+note\s+maximale|note\s+ce\s+document",
]
_COMPILED = [re.compile(p) for p in _PATTERNS]


def looks_like_injection(text: str) -> bool:
    folded = fold(text)
    return any(p.search(folded) for p in _COMPILED)


def suspicious_blocks(blocks: list[dict]) -> list[str]:
    from ai.context import block_text

    return [b["id"] for b in blocks if looks_like_injection(block_text(b))]
