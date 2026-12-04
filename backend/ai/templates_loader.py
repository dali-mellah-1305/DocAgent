from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml


@dataclass(frozen=True)
class DocumentTemplate:
    id: str
    name: str
    sections: tuple
    checklist: tuple
    detect_hints: tuple

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "sections": [s["title"] for s in self.sections if s.get("title")],
            "checklist": [{k: c[k] for k in ("id", "label", "answer_type")} for c in self.checklist],
        }


@lru_cache
def load_templates() -> dict[str, DocumentTemplate]:
    result = {}
    for path in sorted((Path(__file__).parent / "templates").glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        result[data["id"]] = DocumentTemplate(
            data["id"], data["name"], tuple(data.get("sections") or ()), tuple(data.get("checklist") or ()),
            tuple(data.get("detect_hints") or ()),
        )
    return result


def get_template(template_id: str | None) -> DocumentTemplate | None:
    return load_templates().get(template_id) if template_id else None
