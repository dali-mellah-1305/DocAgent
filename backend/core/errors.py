"""Exceptions métier et format d'erreur unique (README §20.1 et §20.13)."""

import logging

from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response

from core.logging import request_id_var

logger = logging.getLogger("docagent.errors")


class AppError(Exception):
    code = "INTERNAL_ERROR"
    status = 500
    message = "Une erreur inattendue est survenue."

    def __init__(self, message: str | None = None, **details):
        super().__init__(message or self.message)
        self.message = message or self.message
        self.details = details


def _error(name: str, code: str, status: int, message: str) -> type[AppError]:
    return type(name, (AppError,), {"code": code, "status": status, "message": message})


ValidationFailed = _error("ValidationFailed", "VALIDATION_ERROR", 400, "Requête invalide.")
AuthRequired = _error("AuthRequired", "AUTH_REQUIRED", 401, "Authentification requise.")
InvalidCredentials = _error("InvalidCredentials", "AUTH_INVALID_CREDENTIALS", 401, "E-mail ou mot de passe incorrect.")
ApiKeyInvalid = _error("ApiKeyInvalid", "API_KEY_INVALID", 401, "Clé API inconnue, révoquée ou insuffisante.")
NotFound = _error("NotFound", "NOT_FOUND", 404, "Ressource introuvable.")
EmailUsed = _error("EmailUsed", "EMAIL_ALREADY_USED", 409, "Cet e-mail est déjà utilisé.")
RevisionConflict = _error("RevisionConflict", "REVISION_CONFLICT", 409, "Le document a été modifié depuis votre dernière lecture.")
SuggestionStale = _error("SuggestionStale", "SUGGESTION_STALE", 409,
                         "Le passage ciblé a été modifié depuis l'analyse. Relancez l'analyse pour obtenir une suggestion à jour.")
SuggestionNotPending = _error("SuggestionNotPending", "SUGGESTION_NOT_PENDING", 409, "Cette suggestion a déjà été traitée.")
AnalysisRunning = _error("AnalysisRunning", "ANALYSIS_ALREADY_RUNNING", 409, "Une analyse est déjà en cours sur ce document.")
RunStateConflict = _error("RunStateConflict", "RUN_STATE_CONFLICT", 409, "La demande n’est plus dans l’état attendu.")
ProposalNotPending = _error("ProposalNotPending", "PROPOSAL_NOT_PENDING", 409, "Cette proposition a déjà été traitée.")
FileTooLarge = _error("FileTooLarge", "FILE_TOO_LARGE", 413, "Le fichier dépasse la taille maximale.")
DocumentTooLong = _error("DocumentTooLong", "DOCUMENT_TOO_LONG", 413, "Le document dépasse la longueur maximale.")
UnsupportedFormat = _error("UnsupportedFormat", "UNSUPPORTED_FORMAT", 415, "Format de fichier non pris en charge.")
PdfNoText = _error("PdfNoText", "PDF_NO_TEXT_LAYER", 422,
                   "Ce PDF ne contient pas de texte sélectionnable (document scanné). L'OCR n'est pas pris en charge.")
FileUnreadable = _error("FileUnreadable", "FILE_UNREADABLE", 422, "Fichier corrompu, protégé ou illisible.")
EmptyDocument = _error("EmptyDocument", "EMPTY_DOCUMENT", 422, "Aucun texte exploitable.")
LLMRefused = _error("LLMRefused", "LLM_REFUSAL", 422, "Le fournisseur IA a refusé de traiter ce contenu.")
LLMProviderError = _error("LLMProviderError", "LLM_PROVIDER_ERROR", 502, "Le fournisseur IA a renvoyé une erreur.")
LLMAuthFailed = _error("LLMAuthFailed", "LLM_AUTH_FAILED", 503, "Gemini a refusé la clé API ou l’accès au modèle.")
LLMQuotaExceeded = _error("LLMQuotaExceeded", "LLM_QUOTA_EXCEEDED", 503, "Le quota Gemini est atteint.")
LLMInvalidOutput = _error("LLMInvalidOutput", "LLM_INVALID_OUTPUT", 502, "La réponse de l'IA n'était pas exploitable.")
LLMUnavailable = _error("LLMUnavailable", "LLM_UNAVAILABLE", 503,
                        "Service IA indisponible. Vos modifications sont enregistrées.")
LLMTimeout = _error("LLMTimeout", "LLM_TIMEOUT", 504, "Le fournisseur IA n'a pas répondu à temps.")


def _body(code: str, message: str, details: dict) -> dict:
    return {"error": {"code": code, "message": message, "details": details, "request_id": request_id_var.get()}}


def exception_handler(exc, context):
    if isinstance(exc, AppError):
        return Response(_body(exc.code, exc.message, exc.details), status=exc.status)
    if isinstance(exc, Http404):
        return Response(_body("NOT_FOUND", NotFound.message, {}), status=404)
    if isinstance(exc, drf.Throttled):
        response = Response(_body("RATE_LIMITED", "Trop de requêtes. Réessayez dans quelques instants.", {}), status=429)
        if exc.wait:
            response["Retry-After"] = str(int(exc.wait) + 1)
        return response
    if isinstance(exc, drf.ValidationError):
        return Response(_body("VALIDATION_ERROR", "Requête invalide.", {"fields": exc.detail}), status=400)
    if isinstance(exc, (drf.NotAuthenticated, drf.AuthenticationFailed)):
        return Response(_body("AUTH_REQUIRED", AuthRequired.message, {}), status=401)
    if isinstance(exc, drf.APIException):
        return Response(_body("VALIDATION_ERROR", str(exc.detail), {}), status=exc.status_code)
    logger.exception("unhandled error")
    return Response(_body("INTERNAL_ERROR", AppError.message, {}), status=500)
