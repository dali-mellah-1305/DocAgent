"""Export Markdown, texte, JSON et DOCX (README §16.6 et §20.10)."""

import io
import json
import re

from ai.context import block_text


def _table_markdown(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    padded = [[c.replace("|", "\\|") for c in r] + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join(lines)


def to_markdown(blocks: list[dict]) -> str:
    parts: list[str] = []
    previous = None
    number = 0
    for item in blocks:
        kind, text = item["type"], block_text(item)
        if kind == "list_item":
            number = number + 1 if item.get("ordered") and previous == "list_item" else 1
            marker = f"{number}." if item.get("ordered") else "-"
            line = "  " * (item.get("level") or 0) + f"{marker} {text}"
        else:
            if kind == "heading":
                line = "#" * (item.get("level") or 1) + f" {text}"
            elif kind == "quote":
                line = "> " + text.replace("\n", "\n> ")
            elif kind == "code":
                line = f"```\n{text}\n```"
            elif kind == "table":
                line = _table_markdown(item.get("rows") or [])
            else:
                # Empêche un paragraphe d'être relu comme titre ou liste.
                line = re.sub(r"^(\s*)([#>]|[-+*]\s|\d+[.)]\s)", r"\1\\\2", text)
        if parts:
            parts.append("\n" if kind == previous == "list_item" else "\n\n")
        parts.append(line)
        previous = kind
    return "".join(parts) + "\n"


def to_text(blocks: list[dict]) -> str:
    parts = []
    for item in blocks:
        kind, text = item["type"], block_text(item)
        if kind == "heading":
            underline = "=" if (item.get("level") or 1) == 1 else "-"
            parts.append(f"{text}\n{underline * len(text)}\n")
        elif kind == "list_item":
            parts.append("  " * (item.get("level") or 0) + f"• {text}")
        else:
            parts.append(f"{text}\n")
    return "\n".join(parts).rstrip() + "\n"


def summary_markdown(summary: dict) -> str:
    titles = {"executive_summary": "Résumé", "key_points": "Points clés", "decisions": "Décisions",
              "actions": "Actions", "open_questions": "Questions ouvertes", "caveats": "Réserves"}
    lines = ["## Synthèse"]
    for key, title in titles.items():
        items = summary.get(key) or []
        if not items:
            continue
        lines.append(f"\n### {title}\n")
        for item in items:
            extra = ""
            if key == "actions":
                extra = f" — Responsable : {item.get('owner') or 'non précisé'} — Échéance : {item.get('due') or 'non précisée'}"
            lines.append(f"- {item['text']}{extra}")
    return "\n".join(lines) + "\n"


def to_json(document: dict, blocks: list[dict], exported_at: str, *, summary=None, change_log=None,
            health=None) -> str:
    placeholders = [{"block_id": b["id"], "text": m}
                    for b in blocks for m in re.findall(r"\[À (?:COMPLÉTER|ARBITRER)[^\]]*\]", block_text(b))]
    payload = {
        "docagent_export_version": "1.0",
        "document": {"id": str(document["_id"]), "title": document["title"], "language": document.get("language"),
                     "template_id": document.get("template_id"), "revision": document["revision"],
                     "exported_at": exported_at},
        "blocks": blocks,
        "markdown": to_markdown(blocks),
        "health_score": {"global": health.get("global"), "band": health.get("band")} if health else None,
        "summary": summary,
        "change_log": change_log,
        "placeholders": placeholders,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def to_docx(blocks: list[dict], title: str, summary: dict | None = None) -> bytes:
    import docx

    def clean(text: str) -> str:  # XML interdit certains caractères de contrôle
        return "".join(c for c in text if c in "\n\t" or ord(c) >= 32)

    document = docx.Document()
    document.core_properties.title = clean(title)[:250]
    document.core_properties.author = "DocAgent"
    for item in blocks:
        kind, text = item["type"], clean(block_text(item))
        if kind == "heading":
            document.add_heading(text, level=item.get("level") or 1)
        elif kind == "list_item":
            style = "List Number" if item.get("ordered") else "List Bullet"
            level = item.get("level") or 0
            document.add_paragraph(text, style=f"{style} {min(level + 1, 3)}" if level else style)
        elif kind == "quote":
            document.add_paragraph(text, style="Quote")
        elif kind == "table":
            rows = item.get("rows") or []
            if rows:
                table = document.add_table(rows=len(rows), cols=max(len(r) for r in rows))
                table.style = "Table Grid"
                for i, row in enumerate(rows):
                    for j, cell in enumerate(row):
                        table.cell(i, j).text = clean(cell)
        else:
            document.add_paragraph(text)
    if summary:
        for line in summary_markdown(summary).splitlines():
            if line.startswith("### "):
                document.add_heading(line[4:], level=3)
            elif line.startswith("## "):
                document.add_heading(line[3:], level=2)
            elif line.startswith("- "):
                document.add_paragraph(clean(line[2:]), style="List Bullet")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
