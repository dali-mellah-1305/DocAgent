"""Rendu du document pour les agents (README §17.3)."""

from dataclasses import dataclass, field


def block_text(block: dict) -> str:
    if block["type"] == "table":
        rows = block.get("rows") or []
        return "\n".join("| " + " | ".join(r) + " |" for r in rows)
    return block.get("text") or ""


def document_text(blocks: list[dict]) -> str:
    return "\n".join(block_text(b) for b in blocks)


def count_words(text: str) -> int:
    return len([w for w in text.split() if any(c.isalnum() for c in w)])


def escape(text: str) -> str:
    """Empêche le contenu de fermer les délimiteurs du prompt (INJ-04)."""
    return text.replace("</", "<\\/")


def render_blocks(blocks: list[dict]) -> str:
    lines = []
    for b in blocks:
        kind = b["type"]
        if kind in ("heading", "list_item"):
            kind = f"{kind}:{b.get('level') or 0}"
        text = escape(block_text(b)).replace("\n", " / " if b["type"] != "table" else "\n")
        note = " (lecture seule, ne pas proposer de modification)" if b["type"] == "table" else ""
        lines.append(f"[{b['id']}|{kind}]{note} {text}")
    return "\n".join(lines)


@dataclass
class RenderedDocument:
    id: str
    blocks: list[dict]
    language: str = "fr"
    template_id: str | None = None
    words: int = field(init=False)

    def __post_init__(self):
        self.words = count_words(document_text(self.blocks))

    def render(self, blocks: list[dict] | None = None) -> str:
        return (f'<document id="{self.id}" lang="{self.language}" template="{self.template_id or "auto"}" '
                f'words="{self.words}">\n{render_blocks(self.blocks if blocks is None else blocks)}\n</document>')

    @property
    def by_id(self) -> dict:
        return {b["id"]: b for b in self.blocks}


def segments(blocks: list[dict], max_words: int) -> list[tuple[dict | None, list[dict]]]:
    """Découpe sur des frontières de blocs ; renvoie (bloc de contexte précédent, blocs du segment)."""
    result, current, total, previous = [], [], 0, None
    for b in blocks:
        words = count_words(block_text(b))
        if current and total + words > max_words:
            result.append((previous, current))
            previous, current, total = current[-1], [], 0
        current.append(b)
        total += words
    if current:
        result.append((previous, current))
    return result
