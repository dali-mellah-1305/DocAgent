"""Efforts, plafonds et versions de prompts (README §17.8)."""

EFFORT = {
    "intent": "low",
    "analyzer": "medium", "writing": "low", "coherence": "high", "completeness": "medium",
    "structure": "medium", "summarization": "low", "assistant": "low", "extraction": "medium",
    "generation": "medium",
}
PROMPT_VERSION = {name: f"{name}.v1" for name in EFFORT}
MAX_SUGGESTIONS_PER_BLOCK = 5
MAX_SUGGESTIONS_PER_RUN = 80
WRITING_SEGMENT_WORDS = 2500
RUN_TIMEOUT_S = 180
SYNC_TIMEOUT_S = 60
