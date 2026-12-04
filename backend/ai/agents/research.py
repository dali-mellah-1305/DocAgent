"""Research Agent (README §17.5.9) : désactivé dans le MVP, interface seulement."""


class FeatureDisabled(RuntimeError):
    code = "FEATURE_DISABLED"


def research(claims: list[str], *, allowed_domains: list[str] | None = None):
    raise FeatureDisabled("La recherche externe n'est pas disponible dans cette version.")
