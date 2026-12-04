"""Normalisation et segmentation du texte et du Markdown (README §16.6)."""

import re
import unicodedata

from markdown_it import MarkdownIt

from apps.documents.blocks import block

_BULLET = re.compile(r"^(\s*)(?:[-•*+]|(\d{1,3}[.)])|[a-z]\))\s+(.*)$")
_MARKDOWN = re.compile(r"^(#{1,6}\s|\s*[-*+]\s|\s*\d{1,3}[.)]\s|>\s|```)", re.M)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) != "Cc")


def looks_like_markdown(text: str) -> bool:
    return bool(_MARKDOWN.search(text))


def looks_like_title(text: str) -> bool:
    text = text.strip()
    return 0 < len(text) <= 80 and text[-1] not in ".!?;,:" and "\n" not in text


def promote_title(blocks: list[dict]) -> list[dict]:
    """Sans aucun titre, une première ligne courte et isolée devient le titre."""
    if (len(blocks) > 1 and not any(b["type"] == "heading" for b in blocks)
            and blocks[0]["type"] == "paragraph" and looks_like_title(blocks[0]["text"])):
        blocks[0] = {**blocks[0], "type": "heading", "level": 1}
    return blocks


def from_text(text: str) -> list[dict]:
    blocks: list[dict] = []
    paragraph: list[str] = []

    def flush():
        if paragraph:
            blocks.append(block("paragraph", " ".join(paragraph)))
            paragraph.clear()

    for line in normalize_text(text).split("\n"):
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        match = _BULLET.match(line)
        if match:
            flush()
            indent = min(3, len(match[1].expandtabs(2)) // 2)
            blocks.append(block("list_item", match[3].strip(), level=indent, ordered=bool(match[2])))
            continue
        paragraph.append(stripped)
    flush()
    return promote_title(blocks)


def _inline_text(token) -> str:
    parts = []
    for child in token.children or []:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
        elif child.type == "image":
            parts.append(child.content)
    return "".join(parts).strip()


def from_markdown(text: str) -> list[dict]:
    """La mise en forme inline est perdue (MVP) ; le HTML intégré est ignoré."""
    parser = MarkdownIt("commonmark", {"html": True}).enable("table")
    blocks: list[dict] = []
    lists: list[bool] = []
    heading_level = None
    quote_depth = 0
    table_rows: list[list[str]] | None = None
    for token in parser.parse(normalize_text(text)):
        kind = token.type
        if kind in ("bullet_list_open", "ordered_list_open"):
            lists.append(kind.startswith("ordered"))
        elif kind in ("bullet_list_close", "ordered_list_close"):
            lists.pop()
        elif kind == "heading_open":
            heading_level = min(3, int(token.tag[1]))
        elif kind == "blockquote_open":
            quote_depth += 1
        elif kind == "blockquote_close":
            quote_depth -= 1
        elif kind in ("fence", "code_block"):
            blocks.append(block("code", token.content.rstrip("\n")))
        elif kind == "table_open":
            table_rows = []
        elif kind == "tr_open" and table_rows is not None:
            table_rows.append([])
        elif kind == "table_close":
            blocks.append(block("table", rows=table_rows))
            table_rows = None
        elif kind == "inline":
            content = _inline_text(token)
            if table_rows is not None:
                table_rows[-1].append(content)
            elif not content:
                continue
            elif heading_level:
                blocks.append(block("heading", content, level=heading_level))
                heading_level = None
            elif lists:
                blocks.append(block("list_item", content, level=min(3, len(lists) - 1), ordered=lists[-1]))
            elif quote_depth:
                blocks.append(block("quote", content))
            else:
                blocks.append(block("paragraph", content))
    return promote_title(blocks)


def from_content(content: str, fmt: str = "auto") -> list[dict]:
    if fmt == "markdown" or (fmt == "auto" and looks_like_markdown(content)):
        return from_markdown(content)
    return from_text(content)
