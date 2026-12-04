from ai.context import block_text


def unplaced(source_blocks: list[dict], proposed: list[dict]) -> list[str]:
    """Blocs sources non vides qui ne sont cités par aucun bloc proposé."""
    cited = {s for b in proposed for s in b.get("source_block_ids", [])}
    return [b["id"] for b in source_blocks if block_text(b).strip(" :") and b["id"] not in cited
            and not (b["type"] == "heading" and (b.get("level") or 1) > 1) and len(block_text(b).split()) > 1]
