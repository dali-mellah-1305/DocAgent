from django.http import JsonResponse

from ai.providers.router import get_router
from config.env import get_env
from core.mongo import get_client


def health(request):
    return JsonResponse({"status": "ok"})


def ready(request):
    """N'appelle jamais le LLM."""
    try:
        get_client().admin.command("ping")
        mongo = "ok"
    except Exception:
        mongo = "unreachable"
    llm = get_router().status()
    degraded = mongo != "ok" or llm["llm_primary"] != "ok"
    return JsonResponse({"status": "degraded" if degraded else "ok",
                         "checks": {"mongo": mongo, **llm, "agentic_enabled": get_env().agentic_enabled}},
                        status=503 if mongo != "ok" else 200)


def not_found(request, exception=None):
    return JsonResponse({"error": {"code": "NOT_FOUND", "message": "Ressource introuvable.", "details": {},
                                   "request_id": getattr(request, "request_id", "-")}}, status=404)
