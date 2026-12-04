"""Modèle canonique des blocs (README §16.6)."""

import math
import secrets
import string
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai.context import block_text, count_words

_ALPHABET = string.ascii_letters + string.digits
MAX_BLOCKS = 5000


def new_block_id() -> str:
    return "b_" + "".join(secrets.choice(_ALPHABET) for _ in range(8))


class Block(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^b_[A-Za-z0-9]{2,16}$")
    type: Literal["heading", "paragraph", "list_item", "quote", "code", "table"]
    level: int | None = Field(default=None, ge=0, le=3)
    ordered: bool | None = None
    text: str | None = Field(default=None, max_length=100_000)
    rows: list[list[str]] | None = None
    meta: dict[str, int | str] | None = None

    @model_validator(mode="after")
    def _shape(self):
        if self.type == "table":
            if self.rows is None:
                raise ValueError("un tableau exige rows")
        elif self.text is None:
            self.text = ""
        if self.type == "heading" and not self.level:
            self.level = 1
        if self.type == "list_item" and self.level is None:
            self.level = 0
        return self


def block(kind: str, text: str = "", *, level: int | None = None, ordered: bool | None = None,
          rows: list | None = None) -> dict:
    data = Block(id=new_block_id(), type=kind, level=level, ordered=ordered,
                 text=None if kind == "table" else text, rows=rows)
    return data.model_dump(exclude_none=True)


def validate_blocks(items: list) -> list[dict]:
    """Valide une liste venant du client ; lève ValueError."""
    if not isinstance(items, list) or len(items) > MAX_BLOCKS:
        raise ValueError("liste de blocs invalide")
    result = [Block.model_validate(item).model_dump(exclude_none=True) for item in items]
    ids = [b["id"] for b in result]
    if len(ids) != len(set(ids)):
        raise ValueError("identifiants de blocs en double")
    return result


def stats(blocks: list[dict]) -> dict:
    texts = [block_text(b) for b in blocks]
    words = sum(count_words(t) for t in texts)
    return {"words": words, "characters": sum(len(t) for t in texts), "blocks": len(blocks),
            "reading_time_min": max(1, math.ceil(words / 220))}


def title_from(blocks: list[dict]) -> str:
    for item in blocks:
        text = block_text(item).strip()
        if text:
            return (text[:1].upper() + text[1:])[:80]
    return "Document sans titre"
