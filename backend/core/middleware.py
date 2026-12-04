import logging
import re
import secrets
import time

from core.logging import request_id_var

logger = logging.getLogger("docagent.http")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")


class RequestIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        rid = incoming if _SAFE_ID.match(incoming) else f"req_{secrets.token_hex(10)}"
        request.request_id = rid
        token = request_id_var.set(rid)
        started = time.monotonic()
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = rid
            logger.info("request", extra={"route": request.path, "status": response.status_code,
                                          "latency_ms": round((time.monotonic() - started) * 1000)})
            return response
        finally:
            request_id_var.reset(token)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "same-origin"
        response["X-Frame-Options"] = "DENY"
        response["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response["Cache-Control"] = "no-store"
        return response
