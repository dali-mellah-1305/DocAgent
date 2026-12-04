from django.urls import include, path

from apps.accounts.views import LoginView, MeView, RegisterView
from apps.analysis.views import AnalysesView, RunView
from apps.assistant.views import ConversationsView, MessagesView
from apps.documents.views import (
    DiscardView,
    DocumentsView,
    DocumentView,
    HealthScoreView,
    ImportView,
    RestoreView,
    VersionsView,
    VersionView,
)
from apps.exports.views import ExportsView
from apps.generation.views import ActionsView, ExtractionsView, RestructureView, SummariesView
from apps.integrations.views import JobView, ProcessView
from apps.projects.views import ApiKeysView, ApiKeyView, ProjectsView, TemplatesView
from apps.suggestions.views import (
    AcceptView,
    AnswerView,
    BatchView,
    PublishCheckView,
    RejectView,
    SuggestionsView,
)
from apps.workflows.views import CancelView, FeedbackView, ResumeView, WorkflowsView
from core.views import health, ready

document = "documents/<str:document_id>"

api = [
    path("auth/register", RegisterView.as_view()),
    path("auth/login", LoginView.as_view()),
    path("auth/me", MeView.as_view()),
    path("projects", ProjectsView.as_view()),
    path("projects/<str:project_id>/api-keys", ApiKeysView.as_view()),
    path("projects/<str:project_id>/api-keys/<str:key_id>", ApiKeyView.as_view()),
    path("templates", TemplatesView.as_view()),
    path("documents", DocumentsView.as_view()),
    path("documents/import", ImportView.as_view()),
    path(document, DocumentView.as_view()),
    path(f"{document}/versions", VersionsView.as_view()),
    path(f"{document}/versions/<str:version_id>", VersionView.as_view()),
    path(f"{document}/versions/<str:version_id>/restore", RestoreView.as_view()),
    path(f"{document}/versions/<str:version_id>/discard", DiscardView.as_view()),
    path(f"{document}/analyses", AnalysesView.as_view()),
    path("analyses/<str:run_id>", RunView.as_view()),
    path(f"{document}/workflows", WorkflowsView.as_view()),
    path("analyses/<str:run_id>/resume", ResumeView.as_view()),
    path("analyses/<str:run_id>/cancel", CancelView.as_view()),
    path("analyses/<str:run_id>/feedback", FeedbackView.as_view()),
    path(f"{document}/health", HealthScoreView.as_view()),
    path(f"{document}/suggestions", SuggestionsView.as_view()),
    path(f"{document}/suggestions/batch", BatchView.as_view()),
    path("suggestions/<str:suggestion_id>/accept", AcceptView.as_view()),
    path("suggestions/<str:suggestion_id>/reject", RejectView.as_view()),
    path("suggestions/<str:suggestion_id>/answer", AnswerView.as_view()),
    path(f"{document}/actions", ActionsView.as_view()),
    path(f"{document}/summaries", SummariesView.as_view()),
    path(f"{document}/restructure", RestructureView.as_view()),
    path(f"{document}/extractions", ExtractionsView.as_view()),
    path(f"{document}/publish-check", PublishCheckView.as_view()),
    path(f"{document}/conversations", ConversationsView.as_view()),
    path("conversations/<str:conversation_id>/messages", MessagesView.as_view()),
    path(f"{document}/exports", ExportsView.as_view()),
    path("integrations/process", ProcessView.as_view()),
    path("integrations/jobs/<str:job_id>", JobView.as_view()),
    path("health", health),
    path("health/ready", ready),
]

urlpatterns = [path("api/v1/", include(api))]
handler404 = "core.views.not_found"
