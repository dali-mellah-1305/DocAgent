import pytest

from ai.context import RenderedDocument
from ai.extraction import for_request
from ai.intent import IntentOutput, _fast_request, make_plan, normalized, section_numbers
from ai.retrieval import MAX_CONTEXT_WORDS, MAX_PASSAGES, Source, as_document, lead, search


def block(text, block_id="b_001"):
    return {"id": block_id, "type": "paragraph", "text": text}


def test_fast_routes_preserve_explicit_scope_and_defer_composite_requests():
    prompt = "Corrige uniquement les fautes du deuxième paragraphe sans modifier le reste du document."
    doc = RenderedDocument("test", [block("Introduction"), block("Une faute.", "b_002")])
    intent = _fast_request(prompt)
    assert intent is not None
    plan = make_plan(intent, doc, prompt, None, None, 1000)
    assert plan.steps[0].blocks == [doc.blocks[1]]
    assert _fast_request("Corrige les fautes puis résume le document.") is None
    assert _fast_request("Quelle est la date de livraison et corrige les fautes ?") is None
    assert _fast_request("Extrais les responsables du deuxième paragraphe.") is None
    assert _fast_request("Quelle est la date de livraison du projet Atlas ?").operations[0].name == "question_answering"


@pytest.mark.parametrize("prompt", [
    "extracter seulement les certif", "donner moi les certifs", "Extrais les certificats.",
    "donner moi certifications", "Extrais uniquement les noms des certifications",
])
def test_certification_requests_never_fall_back_to_template_fields(prompt):
    schema = for_request("descriptive_sheet", normalized(prompt))
    assert schema["properties"].keys() == {"certifications"}


@pytest.mark.parametrize("prompt,field", [
    ("les skills", "skills"), ("extracter skills", "skills"), ("Donne-moi les compétences", "skills"),
    ("Extrais les langages de programmation", "skills"), ("extract the programming languages", "skills"),
    ("Extrais les noms des compétences", "skills"), ("les langues parlées", "languages"),
    ("Extrais les formations", "education"), ("les expériences professionnelles", "experience"),
    ("les projets", "projects"), ("les centres d'intérêt", "interests"), ("les coordonnées", "contacts"),
    ("le lien GitHub", "contacts"),
])
def test_profile_subjects_map_to_one_dedicated_field(prompt, field):
    assert for_request("descriptive_sheet", normalized(prompt))["properties"].keys() == {field}


def test_template_fields_only_for_a_general_extraction_request():
    specific = for_request("descriptive_sheet", normalized("Donne-moi les points forts"))
    assert specific["properties"].keys() == {"requested_items"}
    assert "« points forts »" in specific["properties"]["requested_items"]["items"]["description"]
    general = for_request("descriptive_sheet", normalized("Extrais les informations de la fiche"))
    assert general["properties"].keys() == {"name", "contact"}


@pytest.mark.parametrize("prompt", [
    "extracter seulement les certif", "donner moi les certifs", "les skills", "extracter skills",
    "Donne-moi les compétences et les langues", "liste les projets du CV",
])
def test_short_extraction_requests_skip_the_intent_call(prompt):
    intent = _fast_request(prompt)
    assert intent is not None and intent.operations[0].name == "extraction"
    assert _fast_request("les compétences manquantes du profil") is None


def heading(text, block_id, level=2):
    return {"id": block_id, "type": "heading", "level": level, "text": text}


REPORT = RenderedDocument("report", [
    heading("SmartCity AI", "h_0", 1), heading("1. Introduction", "h_1"), block("Intro.", "p_1"),
    heading("3. Project Scope", "h_3"), block("Scope.", "p_3"),
    heading("5. Technical Architecture", "h_5"), block("Archi.", "p_5"), heading("5.1 Backend", "h_51", 3),
    block("Django.", "p_51"), heading("6. AI Architecture", "h_6"), block("Models.", "p_6"),
    heading("8. Retrieval", "h_8"), block("RAG.", "p_8"), heading("11. Security", "h_11"), block("Secure.", "p_11"),
], "en")


def plan_for(prompt, operation, scope=None):
    intent = IntentOutput.model_validate({"operations": [{"name": operation, "evidence": prompt, "scope": scope}],
                                          "confidence": "high"})
    return make_plan(intent, REPORT, prompt, None, None, 10000)


def test_section_numbers_are_read_from_the_request():
    assert section_numbers("Identify all contradictions between Sections 5, 6, 7 and 8.") == [5, 6, 7, 8]
    assert section_numbers("cross-referencing Sections 3, 11, 14, 15 and 18") == [3, 11, 14, 15, 18]
    assert section_numbers("Résume les sections 3 à 5 puis la section n° 11") == [3, 4, 5, 11]
    assert section_numbers("La section 2026 du budget") == []


def test_numbered_and_approximate_sections_are_resolved_without_clarification():
    plan = plan_for("Identify all contradictions between Sections 5, 6 and 8", "consistency_check",
                    {"type": "section", "section_title": "Sections 5, 6 and 8"})
    assert plan.clarification is None
    assert plan.steps[0].scope == "Sections 5, 6, 8" and plan.steps[0].narrowed
    assert [b["id"] for b in plan.steps[0].blocks] == ["h_5", "p_5", "h_51", "p_51", "h_6", "p_6", "h_8", "p_8"]
    approximate = plan_for("What does the technical architecture say?", "question_answering",
                           {"type": "section", "section_title": "Technical Architecture"})
    assert approximate.steps[0].scope == "Section « 5. Technical Architecture »"


def test_read_only_requests_answer_instead_of_asking_and_edits_still_ask():
    question = plan_for("What is in the governance chapter?", "question_answering",
                        {"type": "section", "section_title": "Governance"})
    assert question.clarification is None and question.steps[0].scope == "Document entier"
    assert question.adjustments[0]["code"] == "SCOPE_WIDENED"
    correction = plan_for("Corrige la section Governance", "grammar_correction",
                          {"type": "section", "section_title": "Governance"})
    assert correction.clarification and not correction.steps
    cross = plan_for("Evaluate readiness by cross-referencing Sections 3 and 11.", "reference_verification")
    assert cross.steps[0].operation == "question_answering"
    assert [b["id"] for b in cross.steps[0].blocks] == ["h_3", "p_3", "h_11", "p_11"]
    assert {"code": "NO_REFERENCE_DOCUMENT", "operation": "reference_verification"} in cross.adjustments


def test_vague_questions_are_answered_instead_of_asking():
    assert _fast_request("idee de projet quel est").operations[0].name == "question_answering"
    assert _fast_request("le budget c'est combien ?").operations[0].name == "question_answering"
    vague = IntentOutput(clarification="Pourriez-vous préciser votre question ?", confidence="low")
    plan = make_plan(vague, REPORT, "c'est quoi l'idée en gros", None, None, 10000)
    assert plan.clarification is None
    assert (plan.steps[0].operation, plan.steps[0].scope) == ("question_answering", "Document entier")
    assert make_plan(vague, REPORT, "corrige ça", None, None, 10000).clarification
    assert make_plan(vague, REPORT, "fais le nécessaire", None, None, 10000).clarification


@pytest.mark.parametrize("prompt", [
    "tu peux transformer cv en lettre de motivation", "Rédige un e-mail de présentation à partir de ce rapport",
    "fais un post LinkedIn sur ce projet", "Write a cover letter from my CV", "Peux-tu écrire une lettre de motivation",
])
def test_writing_requests_become_content_generation(prompt):
    assert _fast_request(prompt).operations[0].name == "content_generation"


def test_summaries_corrections_and_rewrites_are_not_generation():
    assert _fast_request("fais un résumé des e-mails") is None
    assert _fast_request("corrige les fautes du mail") is None
    plan = plan_for("Transforme le document en lettre de motivation, s'il te plaît", "rephrasing")
    assert plan.clarification is None
    assert (plan.steps[0].operation, plan.steps[0].scope) == ("content_generation", "Document entier")
    rewrite = plan_for("Reformule le paragraphe 1, s'il te plaît", "rephrasing", {"type": "paragraph", "index": 1})
    assert rewrite.steps[0].operation == "rephrasing"


def test_generated_text_follows_the_language_of_the_request():
    from apps.workflows.operations import output_language

    assert output_language("tu peux transformer cv en lettre de motivation") == "français"
    assert output_language("fais un post LinkedIn sur mon profil") == "français"
    assert output_language("Write a cover letter from my CV") == "anglais"
    assert output_language("Rédige une lettre de motivation en anglais") == "anglais"


def test_generated_text_flags_values_missing_from_the_document(monkeypatch):
    from ai.agents.base import AgentResult
    from ai.intent import Parameters, Step
    from ai.schemas import GenerationOutput
    from apps.workflows import operations

    doc = RenderedDocument("cv", [block("Data Analyst in Python (DataCamp), 2025.")], "en")
    output = GenerationOutput.model_validate({
        "title": "Lettre de motivation",
        "content": "Fort de 3 ans d'expérience et certifié en 2025, je rejoindrai [À COMPLÉTER : entreprise 2027].",
        "facts": [{"block_id": "b_001", "quote": "Data Analyst in Python (DataCamp)"},
                  {"block_id": "b_001", "quote": "Expert Kubernetes"}],
        "missing": ["entreprise visée"],
    })
    monkeypatch.setattr(operations, "run_agent", lambda *args, **kwargs: AgentResult("generation", "completed", output=output))
    step = Step("content_generation", doc.blocks, "Rédiger", "Document entier", Parameters())
    answer = operations._generate(None, doc, step, "transforme mon CV en lettre de motivation").answer
    assert answer["citations"] == [{"block_id": "b_001", "quote": "Data Analyst in Python (DataCamp)"}]
    assert answer["content"].startswith("Lettre de motivation\n\nFort de 3 ans")
    assert "À compléter : entreprise visée." in answer["content"]
    assert answer["content"].endswith("À vérifier, absent du document : 3.")


def test_french_question_finds_english_passages_and_the_lead_is_bounded():
    intro = "The SmartCity AI project is an innovative initiative designed to improve urban management."
    filler = [block(f"Sensor maintenance log entry {number} " * 40, f"b_{number:03}") for number in range(2, 9)]
    source = Source("smart", "SmartCity AI", 1, [{"id": "b_000", "type": "heading", "text": "SmartCity AI"},
                                                 block(intro), *filler])
    assert search([source], "idee de projet quel est")[0].text == intro
    assert search([source], "quel est le budget") == []
    passages = lead(source)
    assert [item.text for item in passages[:2]] == ["SmartCity AI", intro]
    assert sum(item.word_count for item in passages) <= MAX_CONTEXT_WORDS and len(passages) <= MAX_PASSAGES


def test_search_bounds_context_and_keeps_identical_citations_in_two_documents():
    sentence = "Le projet Atlas sera livré le 12 mars 2027."
    sources = [Source("atlas", "Projet Atlas", 2, [block(sentence)] + [
        block(f"Atlas dossier {number} " * 150, f"b_{number:03}") for number in range(2, 14)
    ]), Source("ref", "Calendrier Atlas", 3, [block(sentence)])]
    assert not search(sources, "fenêtre potager")
    matches = search(sources, "date projet Atlas livré", require_sources=True)
    assert len(matches) <= MAX_PASSAGES
    assert sum(item.word_count for item in matches) <= MAX_CONTEXT_WORDS
    assert [match.source.document_id for match in matches[:2]] == ["atlas", "ref"]
    rendered, index = as_document(RenderedDocument("atlas", sources[0].blocks), matches)
    assert len(rendered.by_id) == len(index)
    assert index[rendered.blocks[1]["id"]].citation(sentence, "atlas") == {
        "block_id": "b_001", "quote": sentence, "document_id": "ref",
        "document_title": "Calendrier Atlas", "document_revision": 3,
    }
