"""Dédoublonnage, filtre des rejets, conflits, plafonds et tri (README §17.6 et §17.7)."""

from ai import config

_SEVERITY = {"info": 0, "warning": 1, "critical": 2}
_FAMILY_ORDER = {"coherence": 0, "missing": 1, "corrections": 2, "clarity": 3, "structure": 4}
_TEXT_KINDS = ("replace", "delete")


def _overlap(a: dict, b: dict) -> bool:
    return a["block_id"] == b["block_id"] and a["start"] < b["end"] and b["start"] < a["end"]


def consolidate(drafts: list[dict], rejected: set[str], block_order: dict[str, int], dropped: dict) -> list[dict]:
    def drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    # RC-1 : dédoublonnage
    unique: list[dict] = []
    for draft in drafts:
        twin = next((u for u in unique
                     if u["category"] == draft["category"] and u["kind"] == draft["kind"]
                     and u["kind"] not in ("resolve_choice", "question")
                     and _overlap(u["anchors"][0], draft["anchors"][0])
                     and (u["kind"] != "comment" or u["explanation"] == draft["explanation"])), None)
        if twin:
            if _SEVERITY[draft["severity"]] > _SEVERITY[twin["severity"]]:
                unique[unique.index(twin)] = draft
            drop("duplicate")
            continue
        unique.append(draft)

    # RM-08 : une suggestion déjà rejetée n'est pas reproposée
    kept = []
    for draft in unique:
        if draft["fingerprint"] in rejected:
            drop("previously_rejected")
        else:
            kept.append(draft)

    # RC-3 : pas de réécriture d'une valeur contradictoire avant arbitrage
    contested = []
    for draft in kept:
        if draft["kind"] == "resolve_choice":
            patches = [p for o in draft["options"] for p in o["patches"]]
            contested += [{"block_id": p["block_id"], "start": p["start"], "end": p["start"] + len(p["quote"])}
                          for p in patches] or draft["anchors"]

    def touches_contested(draft):
        if draft["kind"] not in _TEXT_KINDS:
            return False
        anchor = draft["anchors"][0]
        for value in contested:
            if _overlap(anchor, value):
                quote = anchor["quote"][max(0, value["start"] - anchor["start"]): value["end"] - anchor["start"]]
                if quote and quote not in (draft["replacement"] or ""):
                    return True
        return False

    filtered = []
    for draft in kept:
        if touches_contested(draft):
            drop("contested_value")
        else:
            filtered.append(draft)

    # RC-2 / RC-5 : plages qui se chevauchent -> alternatives (RC-4 : questions et commentaires exclus)
    group = 0
    edits = [d for d in filtered if d["kind"] in _TEXT_KINDS]
    for i, a in enumerate(edits):
        for b in edits[i + 1:]:
            if _overlap(a["anchors"][0], b["anchors"][0]):
                if not a["conflict_group"] and not b["conflict_group"]:
                    group += 1
                value = a["conflict_group"] or b["conflict_group"] or f"cg_{group}"
                a["conflict_group"] = b["conflict_group"] = value

    # Plafonds : les suggestions les moins graves sont retirées en premier ; tri d'affichage
    ranked = sorted(filtered, key=lambda d: (-_SEVERITY[d["severity"]], _FAMILY_ORDER[d["family"]],
                                             block_order.get(d["anchors"][0]["block_id"], 0),
                                             d["anchors"][0]["start"]))
    per_block: dict[str, int] = {}
    result = []
    for draft in ranked:
        block = draft["anchors"][0]["block_id"]
        important = draft["family"] in ("coherence", "missing")
        if not important and per_block.get(block, 0) >= config.MAX_SUGGESTIONS_PER_BLOCK:
            drop("block_cap")
            continue
        if len(result) >= config.MAX_SUGGESTIONS_PER_RUN:
            drop("run_cap")
            continue
        if not important:
            per_block[block] = per_block.get(block, 0) + 1
        result.append(draft)
    return result
