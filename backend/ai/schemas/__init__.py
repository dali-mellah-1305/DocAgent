"""Modèles Pydantic des sorties d'agents (README §17.5). `extra="forbid"` partout."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Severity = Literal["info", "warning", "critical"]
Confidence = Literal["low", "medium", "high"]
BlockId = str
BLOCK_ID_PATTERN = r"^b_[A-Za-z0-9]{2,16}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentWarning(Strict):
    code: str
    message: str = ""
    block_id: str | None = None


class Quote(Strict):
    block_id: str = Field(pattern=BLOCK_ID_PATTERN)
    quote: str = Field(min_length=1, max_length=600)


# --- Analyzer ---------------------------------------------------------------
class DocumentType(Strict):
    value: str
    confidence: Confidence


class OutlineItem(Strict):
    title: str
    block_ids: list[str]
    inferred: bool = False


class Fact(Strict):
    id: str
    subject: str
    attribute: str
    value: str
    unit: str | None = None
    block_id: str = Field(pattern=BLOCK_ID_PATTERN)
    quote: str = Field(min_length=1, max_length=600)


class StructureIssue(Strict):
    code: Literal["NO_TITLE", "NO_HEADINGS", "MIXED_CONTENT", "SCATTERED_INFORMATION", "LONG_PARAGRAPH",
                  "INCONSISTENT_LIST"]
    explanation: str = Field(max_length=400)
    block_ids: list[str]


class KeyPoint(Strict):
    text: str
    block_ids: list[str]


class AnalyzerOutput(Strict):
    document_type: DocumentType
    language: str
    purpose: str = ""
    audience: str | None = None
    outline: list[OutlineItem] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    structure_issues: list[StructureIssue] = Field(default_factory=list)
    key_points: list[KeyPoint] = Field(default_factory=list)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Writing ------------------------------------------------------------------
class WritingSuggestion(Strict):
    category: Literal["spelling", "grammar", "punctuation", "repetition", "clarity", "ambiguity", "style",
                      "simplification", "tone"]
    severity: Severity
    kind: Literal["replace", "delete", "question"]
    block_id: str = Field(pattern=BLOCK_ID_PATTERN)
    quote: str = Field(min_length=1, max_length=4000)
    original: str
    replacement: str | None = None
    alternatives: list[str] = Field(default_factory=list, max_length=3)
    question: str | None = None
    explanation: str = Field(max_length=600)
    confidence: Confidence
    group_key: str | None = None

    @model_validator(mode="after")
    def _coherent(self):
        if self.original != self.quote:
            raise ValueError("original doit être égal à quote")
        if self.kind == "replace" and not (self.replacement or self.alternatives):
            raise ValueError("replace exige replacement ou alternatives")
        if self.kind == "question" and not self.question:
            raise ValueError("question exige le champ question")
        return self


class WritingOutput(Strict):
    suggestions: list[WritingSuggestion] = Field(max_length=80)
    warnings: list[AgentWarning] = Field(default_factory=list)


class ActionOutput(Strict):
    """Mode action ciblée : alternatives pour la sélection, ou explication."""

    alternatives: list[str] = Field(default_factory=list, max_length=3)
    explanation: str = Field(max_length=1500)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Coherence --------------------------------------------------------------
class CandidateReview(Strict):
    candidate_id: str
    confirmed: bool
    reason: str = ""


class Patch(Strict):
    block_id: str = Field(pattern=BLOCK_ID_PATTERN)
    quote: str = Field(min_length=1)
    replacement: str


class ResolutionOption(Strict):
    label: str = Field(max_length=200)
    patches: list[Patch]


class CoherenceIssue(Strict):
    category: Literal["contradiction", "inconsistency"]
    severity: Severity
    title: str = Field(max_length=200)
    explanation: str = Field(max_length=600)
    anchors: list[Quote]
    options: list[ResolutionOption] = Field(default_factory=list, max_length=5)
    allow_custom: bool = True
    confidence: Confidence


class CoherenceOutput(Strict):
    candidates_review: list[CandidateReview] = Field(default_factory=list)
    issues: list[CoherenceIssue] = Field(default_factory=list, max_length=30)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Completeness -----------------------------------------------------------
class ChecklistStatus(Strict):
    item_id: str
    status: Literal["present", "partial", "missing"]
    evidence: list[Quote] = Field(default_factory=list)


class Insert(Strict):
    position: Literal["after", "replace"]
    block_id: str = Field(pattern=BLOCK_ID_PATTERN)
    quote: str | None = None
    template: str


class Missing(Strict):
    item_id: str
    severity: Severity
    explanation: str = Field(max_length=600)
    question: str = Field(max_length=300)
    answer_type: Literal["text", "date", "person", "number", "choice"]
    insert: Insert
    outside_checklist: bool = False
    confidence: Confidence


class CompletenessOutput(Strict):
    checklist: list[ChecklistStatus] = Field(default_factory=list)
    missing: list[Missing] = Field(default_factory=list, max_length=30)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Structure --------------------------------------------------------------
class ProposedBlock(Strict):
    type: Literal["heading", "paragraph", "list_item", "quote"]
    level: int | None = None
    text: str = Field(min_length=1)
    source_block_ids: list[str] = Field(default_factory=list)
    is_placeholder: bool = False


class StructureOutput(Strict):
    template_id: str
    blocks: list[ProposedBlock] = Field(min_length=1, max_length=400)
    unplaced_block_ids: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Summarization ----------------------------------------------------------
class SummaryItem(Strict):
    text: str
    source_block_ids: list[str]


class ActionItem(Strict):
    text: str
    owner: str | None = None
    due: str | None = None
    source_block_ids: list[str]


class SummaryOutput(Strict):
    executive_summary: list[SummaryItem] = Field(default_factory=list)
    key_points: list[SummaryItem] = Field(default_factory=list)
    decisions: list[SummaryItem] = Field(default_factory=list)
    actions: list[ActionItem] = Field(default_factory=list)
    caveats: list[SummaryItem] = Field(default_factory=list)
    open_questions: list[SummaryItem] = Field(default_factory=list)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Assistant ----------------------------------------------------------------
class AssistantOutput(Strict):
    type: Literal["answer", "suggestions", "action_request", "out_of_scope"]
    message: str = Field(max_length=4000)
    citations: list[Quote] = Field(default_factory=list)
    suggestions: list[WritingSuggestion] = Field(default_factory=list, max_length=10)
    action: Literal["run_analysis", "summarize", "restructure"] | None = None
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Rédaction à partir du document ---------------------------------------------
class GenerationOutput(Strict):
    title: str = Field(max_length=200)
    content: str = Field(max_length=8000)
    facts: list[Quote] = Field(default_factory=list, max_length=30)
    missing: list[str] = Field(default_factory=list, max_length=10)
    warnings: list[AgentWarning] = Field(default_factory=list)


# --- Extraction ----------------------------------------------------------------
class ExtractedField(Strict):
    path: str = Field(min_length=1, max_length=280)
    status: Literal["found", "missing", "ambiguous"]
    source: Quote | None = None


class ExtractionOutput(Strict):
    fields: list[ExtractedField] = Field(default_factory=list, max_length=100)
    warnings: list[AgentWarning] = Field(default_factory=list)


