from core.errors import ValidationFailed


def page_params(request, default_size: int = 20, max_size: int = 100) -> tuple[int, int]:
    try:
        page = int(request.query_params.get("page", 1))
        size = int(request.query_params.get("page_size", default_size))
    except ValueError as exc:
        raise ValidationFailed("Paramètres de pagination invalides.") from exc
    if page < 1 or size < 1 or size > max_size or page > 10_000:
        raise ValidationFailed("Paramètres de pagination invalides.")
    return page, size


def paginated(items: list, page: int, size: int, total: int) -> dict:
    return {"items": items, "page": page, "page_size": size, "total": total}
