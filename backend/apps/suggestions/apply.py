"""Application des suggestions : fonctions pures, sans base de données (README §16.8)."""

import copy
import re

from ai.context import block_text
from ai.verification import anchors as anchoring
from apps.documents.blocks import block as new_block


class Stale(Exception):
    """L'extrait visé n'existe plus dans le texte courant."""


class Draft:
    """Contenu en cours de modification, avec le suivi des blocs touchés."""

    def __init__(self, blocks: list[dict]):
        self.blocks = copy.deepcopy(blocks)
        self.changed: set[str] = set()
        self.inserted: list[tuple[str, str]] = []  # (après, nouveau)
        self.deleted: set[str] = set()

    def find(self, block_id: str) -> dict:
        found = next((b for b in self.blocks if b["id"] == block_id), None)
        if found is None or found["type"] == "table":
            raise Stale()
        return found

    def replace_span(self, block_id: str, quote: str, replacement: str, hint: int | None = None):
        target = self.find(block_id)
        text = target["text"]
        span = anchoring.locate(text, quote, hint)
        if span is None:
            raise Stale()
        start, end = span
        updated = text[:start] + replacement + text[end:]
        if not replacement:
            updated = re.sub(r"  +", " ", updated).strip()
        if updated:
            target["text"] = updated
            self.changed.add(block_id)
        else:
            self.blocks.remove(target)
            self.deleted.add(block_id)

    def insert_after(self, block_id: str, text: str) -> str:
        previous = self.find(block_id) if block_id else None
        index = self.blocks.index(previous) + 1 if previous else len(self.blocks)
        if previous and previous["type"] == "list_item":
            # Après la liste entière, pour un paragraphe indépendant.
            while index < len(self.blocks) and self.blocks[index]["type"] == "list_item":
                index += 1
        created = new_block("paragraph", text)
        self.blocks.insert(index, created)
        self.inserted.append((self.blocks[index - 1]["id"] if index else "", created["id"]))
        return created["id"]

    def summary(self) -> dict:
        by_id = {b["id"]: b for b in self.blocks}
        return {
            "changed_blocks": [by_id[i] for i in self.changed if i in by_id],
            "inserted_blocks": [{"after_block_id": after, "block": by_id[i]} for after, i in self.inserted],
            "deleted_block_ids": sorted(self.deleted),
        }


def contradiction_targets(suggestion: dict) -> list[dict]:
    """Emplacements à modifier pour une valeur libre : les valeurs des options, sinon les preuves."""
    seen, targets = set(), []
    for option in suggestion.get("options") or []:
        for patch in option["patches"]:
            key = (patch["block_id"], patch["quote"])
            if key not in seen:
                seen.add(key)
                targets.append(patch)
    return targets or [{"block_id": a["block_id"], "quote": a["quote"], "start": a["start"]}
                       for a in suggestion["anchors"]]


def apply_suggestion(draft: Draft, suggestion: dict, *, option_id: str | None = None,
                     custom_value: str | None = None, alternative_index: int | None = None,
                     answer: str | None = None):
    kind = suggestion["kind"]
    anchor = suggestion["anchors"][0]
    if kind in ("replace", "delete"):
        replacement = suggestion.get("replacement") or ""
        if alternative_index:
            alternatives = suggestion.get("alternatives") or []
            if not 1 <= alternative_index <= len(alternatives):
                raise ValueError("alternative inconnue")
            replacement = alternatives[alternative_index - 1]
        draft.replace_span(anchor["block_id"], suggestion["original"], replacement, anchor.get("start"))
    elif kind == "resolve_choice":
        if custom_value:
            if not suggestion.get("allow_custom"):
                raise ValueError("valeur libre non autorisée")
            patches = [{**t, "replacement": custom_value} for t in contradiction_targets(suggestion)]
        else:
            option = next((o for o in suggestion["options"] if o["option_id"] == option_id), None)
            if option is None:
                raise ValueError("option inconnue")
            patches = option["patches"]
        # De droite à gauche : les positions précédentes restent valides.
        for patch in sorted(patches, key=lambda p: (p["block_id"], -p.get("start", 0))):
            draft.replace_span(patch["block_id"], patch["quote"], patch["replacement"], patch.get("start"))
    elif kind == "question":
        if not answer:
            raise ValueError("réponse requise")
        insert = suggestion["question"]["insert"]
        # Insertion littérale dans le gabarit : aucun LLM, aucune invention.
        text = insert["template"].replace("{{answer}}", answer)
        if insert["position"] == "after":
            draft.insert_after(insert["block_id"], text)
        else:
            draft.replace_span(insert["block_id"], insert["quote"], text, anchor.get("start"))
    else:
        raise ValueError("ce type de suggestion ne modifie pas le texte")


def reanchor(suggestion: dict, blocks_by_id: dict) -> tuple[bool, list[dict]]:
    """Recalcule les positions. (valide, ancres mises à jour)."""
    anchors = []
    for anchor in suggestion["anchors"]:
        target = blocks_by_id.get(anchor["block_id"])
        if target is None:
            return False, suggestion["anchors"]
        text = block_text(target)
        if anchor.get("scope") == "block":
            anchors.append({**anchor, "start": 0, "end": len(text), "quote": text})
            continue
        span = anchoring.locate(text, anchor["quote"], anchor.get("start"))
        if span is None:
            return False, suggestion["anchors"]
        anchors.append({**anchor, "start": span[0], "end": span[1], "quote": text[span[0]:span[1]]})
    for option in suggestion.get("options") or []:
        for patch in option["patches"]:
            target = blocks_by_id.get(patch["block_id"])
            if target is None or anchoring.locate(block_text(target), patch["quote"]) is None:
                return False, suggestion["anchors"]
    return True, anchors
