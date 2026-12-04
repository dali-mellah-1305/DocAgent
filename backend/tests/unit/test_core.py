import pytest

from ai.agents.base import AgentResult
from ai.context import RenderedDocument
from ai.extraction import extract
from ai.schemas import ExtractionOutput
from ai.verification import anchors, entities, markup
from apps.documents import importers, segmentation
from apps.suggestions import apply
from core import errors


def test_locate_exact_normalized_and_hint():
    assert anchors.locate("abc abc", "abc", hint=5) == (4, 7)
    start, end = anchors.locate("L’équipe  projet", "L'équipe projet")
    assert "L’équipe  projet"[start:end] == "L’équipe  projet"
    assert anchors.locate("abc", "zzz") is None


def test_entities():
    assert "15000" in entities.new_entities("Budget de 15 000 €", "Budget de 12 000 €")
    assert entities.new_entities("Le budget est de 12 000 €.", "budget : 12 000 €") == []
    assert entities.lost_entities("Livraison le 15 janvier", "Livraison en janvier") == ["15"]
    assert markup.adds_markup("<script>x</script>", "x")


def test_apply_replace_and_stale():
    blocks = segmentation.from_text("Les participant ont rappelé la date.")
    suggestion = {"kind": "replace", "original": "participant", "replacement": "participants",
                  "anchors": [{"block_id": blocks[0]["id"], "start": 4}]}
    draft = apply.Draft(blocks)
    apply.apply_suggestion(draft, suggestion)
    assert draft.blocks[0]["text"].startswith("Les participants ont")
    assert blocks[0]["text"].startswith("Les participant ont")
    with pytest.raises(apply.Stale):
        apply.apply_suggestion(apply.Draft(blocks), {**suggestion, "original": "absent"})


def test_markdown_segmentation():
    blocks = segmentation.from_markdown("# Titre\n\nTexte **gras**.\n\n- un\n- deux\n")
    assert [b["type"] for b in blocks] == ["heading", "paragraph", "list_item", "list_item"]
    assert blocks[1]["text"] == "Texte gras."
    assert len({b["id"] for b in blocks}) == 4


@pytest.mark.parametrize("name,data", [("a.pdf", b"not a pdf"), ("a.docx", b"not a zip"), ("a.exe", b"MZ"),
                                       ("a.txt", b"")])
def test_import_rejects(name, data):
    with pytest.raises(errors.AppError):
        importers.import_file(name, data)


def test_extraction_only_keeps_typed_values_from_known_sources(monkeypatch):
    blocks = segmentation.from_text("Karim. Budget : 12 000. Date à confirmer.")
    block_id = blocks[0]["id"]
    output = ExtractionOutput.model_validate({"fields": [
        {"path": "budget", "status": "found", "source": {"block_id": block_id, "quote": "12 000"}},
        {"path": "owner", "status": "found", "source": {"block_id": block_id, "quote": "Sophie"}},
        {"path": "date", "status": "ambiguous"},
        {"path": "actions[0].unlisted", "status": "found", "source": {"block_id": block_id, "quote": "Karim"}},
    ]})
    monkeypatch.setattr("ai.extraction.run_agent", lambda *args, **kwargs: AgentResult(
        "extraction", "completed", output=output))
    schema = {"type": "object", "properties": {
        "budget": {"type": "integer"}, "owner": {"type": "string"}, "date": {"type": "string"},
        "actions": {"type": "array", "items": {"type": "object", "properties": {"owner": {"type": "string"}}}},
    }}
    result, trace = extract(None, RenderedDocument("test", blocks), schema)
    assert result["data"] == {"budget": 12000, "owner": None, "date": None, "actions": []}
    assert [field["status"] for field in result["fields"]] == ["found", "missing", "ambiguous"]
    assert trace["output_summary"]["drop_reasons"] == {"unknown_path": 1, "unsupported_value": 1}


def test_extraction_lists_are_split_and_never_receive_contact_details(monkeypatch):
    blocks = segmentation.from_text(
        "Contact — Email : camille@example.org — Phone : +33 1 02 03 04 05\n\n"
        "Programming Languages & Technologies : C, C++, Python, Data Tools (Excel, Power BI). Languages — French"
    )
    contact, skills = blocks[0]["id"], blocks[1]["id"]
    line = "Programming Languages & Technologies : C, C++, Python, Data Tools (Excel, Power BI). Languages — French"
    output = ExtractionOutput.model_validate({"fields": [
        {"path": "skills[0]", "status": "found", "source": {"block_id": skills, "quote": line}},
        {"path": "skills[3]", "status": "found", "source": {"block_id": contact, "quote": "camille@example.org"}},
        {"path": "skills[5]", "status": "found", "source": {"block_id": skills, "quote": "Python"}},
        {"path": "skills[6]", "status": "found", "source": {"block_id": skills, "quote": "C++"}},
    ]})
    monkeypatch.setattr("ai.extraction.run_agent", lambda *args, **kwargs: AgentResult(
        "extraction", "completed", output=output))
    schema = {"type": "object", "properties": {"skills": {"type": "array", "items": {"type": "string"}}}}
    result, trace = extract(None, RenderedDocument("test", blocks), schema)
    assert result["data"] == {"skills": ["C", "C++", "Python", "Data Tools (Excel, Power BI)"]}
    assert [field["path"] for field in result["fields"]] == [f"skills[{index}]" for index in range(4)]
    assert all(field["source"]["block_id"] == skills for field in result["fields"])
    assert trace["output_summary"]["drop_reasons"] == {"contact_value": 1, "duplicate_value": 2}
