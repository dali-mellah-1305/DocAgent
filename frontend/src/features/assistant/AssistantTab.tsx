import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { ErrorBanner, useBackendReadiness } from "../../components/common";
import { Banner, Button, fieldClass, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api } from "../../lib/api";
import { cn } from "../../lib/format";
import { type Selection, useUi } from "../../stores/ui";
import type { DocumentMeta, Message, Page, Suggestion } from "../../types/api";
import type { TargetedAction } from "../editor/useTargetedAction";
import { SuggestionCard } from "../suggestions/SuggestionCard";
import { useWorkspace } from "../workspace/context";
import { WorkflowReply } from "./WorkflowReply";

const Markdown = lazy(() => import("react-markdown"));
const maxReferences = 3;

export type AssistantPrompt = { key: number; text: string; selection: Selection | null };
type Request = { content: string; target: Selection | null; sourceIds: string[] };

export function AssistantTab({
  targeted,
  prompt,
  ask,
  summarize,
}: {
  targeted: TargetedAction;
  prompt: AssistantPrompt | null;
  ask: (text?: string) => void;
  summarize: () => void;
}) {
  const workspace = useWorkspace();
  const client = useQueryClient();
  const agentic = useBackendReadiness().data?.checks?.agentic_enabled === true;
  const { selection, setTab, setActive, setFamily } = useUi();
  const [text, setText] = useState(prompt?.text ?? "");
  const [whole, setWhole] = useState(false);
  const [sending, setSending] = useState<Request | null>(null);
  const [failure, setFailure] = useState<(Request & { error: unknown }) | null>(null);
  const [showReferences, setShowReferences] = useState(false);
  const [referenceIds, setReferenceIds] = useState<string[]>([]);
  const end = useRef<HTMLDivElement>(null);
  const { doc } = workspace;
  const currentSelection = selection ?? (prompt && !whole ? prompt.selection : null);
  const target = whole ? null : currentSelection;
  const references = useQuery({
    queryKey: ["assistant-references", doc.project_id],
    queryFn: () => api.get<Page<DocumentMeta>>(`/documents?project_id=${doc.project_id}&page_size=100`),
    enabled: Boolean(agentic && !target && showReferences && doc.project_id),
  });

  useEffect(() => {
    if (!prompt) return;
    setText(prompt.text);
    setWhole(false);
    document.getElementById("assistant-input")?.focus();
  }, [prompt]);

  const conversations = useQuery({
    queryKey: ["conversations", doc.id],
    queryFn: () => api.get<Page<{ id: string }>>(`/documents/${doc.id}/conversations`),
  });
  const conversationId = conversations.data?.items[0]?.id;
  const messages = useQuery({
    queryKey: ["messages", conversationId],
    queryFn: () => api.get<Page<Message>>(`/conversations/${conversationId}/messages?order=recent`),
    enabled: Boolean(conversationId),
  });

  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [messages.data, sending]);

  async function send({ content, target, sourceIds }: Request) {
    if (!content.trim() || sending) return;
    setSending({ content, target, sourceIds });
    setFailure(null);
    let id = conversationId;
    try {
      if (!(await workspace.flush())) return;
      setText("");
      if (!id && !conversations.isSuccess) {
        const existing = await conversations.refetch({ throwOnError: true });
        id = existing.data?.items[0]?.id;
      }
      if (agentic) {
        const queued = await api.post<{ conversation_id: string }>(`/documents/${doc.id}/workflows`, {
          prompt: content.trim(), selection: target ?? undefined, conversation_id: id,
          source_ids: sourceIds.length ? sourceIds : undefined,
        });
        id = queued.conversation_id;
        setReferenceIds([]);
      } else {
        if (!id) id = (await api.post<{ id: string }>(`/documents/${doc.id}/conversations`)).id;
        await api.post(`/conversations/${id}/messages`, { content: content.trim(), selection: target ?? undefined });
      }
      workspace.refresh();
    } catch (error) {
      setFailure({ error, content, target, sourceIds });
    } finally {
      await client.invalidateQueries({ queryKey: ["conversations", doc.id] });
      await client.invalidateQueries({ queryKey: ["messages", id] });
      setSending(null);
    }
  }

  const runAction = (action: NonNullable<Message["action"]>) => {
    if (action === "run_analysis") workspace.analyze();
    else if (action === "summarize") summarize();
    else setTab("synthesis");
  };

  const items = messages.data?.items ?? [];

  return (
    <div className="assistant-chat">
      <div className="assistant-context">
        <label>
          {fr.assistant.scope}
          <select
            aria-label={fr.assistant.scope}
            value={target ? "selection" : "document"}
            onChange={(event) => setWhole(event.target.value === "document")}
          >
            <option value="document">{fr.assistant.wholeDocument}</option>
            <option value="selection" disabled={!currentSelection}>{fr.assistant.selectedPassage}</option>
          </select>
        </label>
        {target && <p className="truncate" title={target.quote}>« {target.quote} »</p>}
        {agentic && !target && doc.project_id && (
          <details className="mt-2" onToggle={(event) => setShowReferences(event.currentTarget.open)}>
            <summary className="cursor-pointer">Documents de référence{referenceIds.length ? ` (${referenceIds.length})` : ""}</summary>
            {references.isLoading && <Spinner label="Chargement des documents" />}
            {references.error && <ErrorBanner error={references.error} onRetry={() => void references.refetch()} />}
            {references.data && (references.data.items.some((item) => item.id !== doc.id) ? (
              <div className="mt-1 max-h-36 space-y-1 overflow-auto">
                {references.data.items.filter((item) => item.id !== doc.id).map((item) => (
                  <label key={item.id}>
                    <input type="checkbox" checked={referenceIds.includes(item.id)}
                      disabled={Boolean(sending) || (!referenceIds.includes(item.id) && referenceIds.length >= maxReferences)}
                      onChange={(event) => setReferenceIds(event.target.checked
                        ? [...referenceIds, item.id] : referenceIds.filter((id) => id !== item.id))} />
                    <span className="truncate" title={item.title}>{item.title}</span>
                  </label>
                ))}
              </div>
            ) : <p>Aucun autre document dans ce projet.</p>)}
          </details>
        )}
      </div>
      <section className="assistant-quick-actions" aria-label={fr.assistant.quickActions}>
        <h3>{fr.assistant.quickActions}</h3>
        <div>
          <Button size="sm" busy={workspace.analyzing} onClick={workspace.analyze}>{fr.workspace.analyze}</Button>
          <Button size="sm" busy={targeted.pending} onClick={() => target
            ? void targeted.run({ action: "correct", selection: target })
            : workspace.analyzeFamily("corrections")}>{fr.selection.correct}</Button>
          <Button size="sm" disabled={workspace.analyzing} onClick={() => target
            ? ask(fr.selection.coherencePrompt)
            : workspace.analyzeFamily("coherence")}>{fr.selection.coherence}</Button>
          <Button size="sm" onClick={() => target ? ask(fr.selection.summaryPrompt) : summarize()}>
            {fr.selection.summarize}
          </Button>
        </div>
      </section>
      <div className="assistant-messages space-y-3" role="log" aria-live="polite">
        {targeted.pending && <Spinner label={fr.selection.running} />}
        {targeted.failure && <ErrorBanner error={targeted.failure.error} onRetry={() => void targeted.run(targeted.failure!.request)} />}
        {targeted.result?.message && <Banner tone="info">{targeted.result.message}</Banner>}
        {targeted.result?.suggestions.map((suggestion) => <TargetedReview key={suggestion.id} suggestion={suggestion} />)}
        {conversations.error && !failure ? <ErrorBanner error={conversations.error} onRetry={() => void conversations.refetch()} /> : null}
        {items.map((message) => (
          <article
            key={message.id}
            className={cn(
              "rounded-lg border border-border p-3",
              message.role === "user" ? "ml-6 bg-primary-soft" : "bg-background",
              message.role === "notice" && "border-danger bg-danger-bg",
            )}
          >
            <h3 className="mb-1 text-xs font-semibold text-muted">
              {message.role === "user" ? fr.assistant.you : fr.assistant.bot}
            </h3>
            {message.role === "user" && message.selection && (
              <p className="mb-1 truncate text-xs text-muted" title={message.selection.quote}>« {message.selection.quote} »</p>
            )}
            {message.response_type === "workflow" && message.analysis_run_id ? (
              <WorkflowReply id={message.analysis_run_id} />
            ) : (
            <div className="space-y-2 [&_ul]:list-disc [&_ul]:pl-5">
              <Suspense fallback={<p className="whitespace-pre-wrap">{message.content}</p>}>
                <Markdown disallowedElements={["img"]}>{message.content}</Markdown>
              </Suspense>
            </div>
            )}
            {message.citations && message.citations.length > 0 && (
              <ol className="mt-2 space-y-1">
                {message.citations.map((citation, index) => (
                  <li key={index}>
                    <button
                      type="button"
                      className="text-left text-primary hover:underline"
                      onClick={() => workspace.goTo(citation.block_id, citation.quote)}
                    >
                      [{index + 1}] « {citation.quote} »
                    </button>
                  </li>
                ))}
              </ol>
            )}
            {message.action && (
              <Button size="sm" className="mt-2" onClick={() => runAction(message.action!)}>
                {fr.assistant.actions[message.action]}
              </Button>
            )}
            {message.suggestion_ids && message.suggestion_ids.length > 0 && (
              <Button
                size="sm"
                className="mt-2"
                onClick={() => {
                  setFamily(null);
                  setActive(message.suggestion_ids![0]);
                  setTab("suggestions");
                }}
              >
                {fr.assistant.review(message.suggestion_ids.length)}
              </Button>
            )}
          </article>
        ))}
        {sending && (
          <>
            <p className="ml-6 rounded-lg bg-primary-soft p-3">{sending.content}</p>
            <Spinner label={fr.assistant.thinking} />
          </>
        )}
        {failure && <ErrorBanner error={failure.error} onRetry={() => send(failure)} />}
        <div ref={end} />
      </div>

      <form
        className="assistant-composer"
        onSubmit={(event) => {
          event.preventDefault();
          void send({ content: text, target, sourceIds: target ? [] : referenceIds });
        }}
      >
        <div className="assistant-compose-row">
          <input
            id="assistant-input"
            className={fieldClass}
            value={text}
            maxLength={4000}
            aria-label={fr.assistant.label}
            placeholder={fr.assistant.placeholder}
            onChange={(event) => setText(event.target.value)}
          />
          <Button
            type="submit"
            variant="primary"
            size="icon"
            busy={Boolean(sending)}
            disabled={!text.trim()}
            aria-label={fr.assistant.send}
            title={fr.assistant.send}
          >
            {!sending && <ArrowUp aria-hidden className="size-4" />}
          </Button>
        </div>
        <p className="text-xs text-muted">{fr.assistant.disclaimer}</p>
      </form>
    </div>
  );
}

function TargetedReview({ suggestion }: { suggestion: Suggestion }) {
  const [status, setStatus] = useState<string | null>(null);
  if (status) return <Banner tone={status === "rejected" ? "info" : "success"}>
    {status === "rejected" ? fr.suggestions.rejected : fr.suggestions.applied}
  </Banner>;
  return <ul><SuggestionCard suggestion={suggestion} comparison onDecision={setStatus} /></ul>;
}
