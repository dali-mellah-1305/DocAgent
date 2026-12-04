"""Validation stricte des corps de requête (pas d'objets bruts transmis à MongoDB)."""

from pydantic import BaseModel, ConfigDict, ValidationError

from core.errors import ValidationFailed


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


def parse_body[T: BaseModel](model: type[T], data) -> T:
    if data is None or data == "":
        data = {}
    if not isinstance(data, dict):
        raise ValidationFailed("Le corps de la requête doit être un objet JSON.")
    try:
        return model.model_validate(dict(data))
    except ValidationError as exc:
        fields = {".".join(str(p) for p in e["loc"]) or "body": e["msg"] for e in exc.errors()}
        raise ValidationFailed(fields=fields) from exc
