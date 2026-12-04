import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { ErrorBanner } from "../../components/common";
import { Banner, Button, fieldClass, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, type ApiError } from "../../lib/api";
import { useUi } from "../../stores/ui";
import type { Run, RunFeedback, WorkflowCitation, WorkflowReport } from "../../types/api";
import { AnalysisProgress } from "../analysis/AnalysisProgress";
import { DiffInline } from "../suggestions/DiffInline";
import { SummaryContent } from "../synthesis/SummaryContent";
import { useWorkspace } from "../workspace/context";

const active = (run: Run | undefined) => run?.status === "queued" || run?.status === "running";

function Sources({ items }: { items: WorkflowCitation[] }) {
  const { goTo } = useWorkspace();
  return (
    <ul className="space-y-1">
      {items.map((item, index) => (
        <li key={index}>
          {item.document_id ? (
            <Link className="block text-left text-primary underline" to={`/documents/${item.document_id}`}>
              {item.document_title ?? fr.synthesis.source}{item.document_revision ? ` · v${item.document_revision}` : ""}
              <span className="block">« {item.quote} »</span>
            </Link>
          ) : (
            <Button className="text-left whitespace-normal" variant="link" onClick={() => goTo(item.block_id, item.quote)}>
              {item.quote ? `« ${item.quote} »` : fr.synthesis.source}
            </Button>
          )}
        </li>
      ))}
    </ul>
  );
}

const fieldNames: Record<string, string> = {
  owners: "Responsable", deadlines: "Échéance", dates: "Date", people: "Personne",
  amounts: "Montant", actions: "Action", decisions: "Décision", key_facts: "Fait clé",
  certifications: "Certification", skills: "Compétence", languages: "Langue", education: "Formation",
  experience: "Expérience", projects: "Projet", interests: "Centre d’intérêt", contacts: "Coordonnée",
  requested_items: "Élément demandé",
};

function Report({ report }: { report: WorkflowReport }) {
  return (
    <section className="space-y-2 rounded-md border border-border p-2">
      <h3 className="font-semibold">{report.title}</h3>
      {report.message && <p>{report.message}</p>}
      {!report.message && !report.items.length && !report.fields?.length && <p>{fr.workflow.emptyReport}</p>}
      {report.items.map((item, index) => (
        <div className="space-y-1 border-t border-border pt-2" key={index}>
          <p>{item.text}</p>
          {(item.before !== undefined || item.after !== undefined) && <DiffInline before={item.before ?? ""} after={item.after ?? ""} />}
          <Sources items={item.sources} />
        </div>
      ))}
      {report.fields?.map((field) => (
        <div key={field.path}>
          <strong title={field.path}>{fieldNames[field.path.replace(/\[\d+\]$/, "")] ?? field.path}</strong>{" · "}
          {field.value === null ? fr.synthesis.extractionStatus[field.status] : String(field.value)}
          {field.source && <Sources items={[field.source]} />}
        </div>
      ))}
    </section>
  );
}

const finished = (run: Run) => run.status === "completed" || run.status === "partial" || run.status === "failed";

function Feedback({ path, feedback, onChange }: {
  path: string;
  feedback: RunFeedback | null | undefined;
  onChange: (feedback: RunFeedback | null) => void;
}) {
  const [busy, setBusy] = useState<"up" | "down" | "comment" | null>(null);
  const [comment, setComment] = useState(feedback?.comment ?? "");
  const [writing, setWriting] = useState(false);
  const rating = feedback?.rating;

  async function send(next: "up" | "down", text?: string) {
    setBusy(text === undefined ? next : "comment");
    try {
      if (next === rating && text === undefined) {
        await api.delete(`${path}/feedback`);
        onChange(null);
        setWriting(false);
        toast(fr.workflow.feedback.removed);
      } else {
        const body = text === undefined ? { rating: next } : { rating: next, comment: text };
        const saved = await api.post<{ feedback: RunFeedback }>(`${path}/feedback`, body);
        onChange(saved.feedback);
        setWriting(next === "down" && text === undefined);
        if (text !== undefined || next === "up") toast.success(fr.workflow.feedback.saved);
      }
    } catch (error) {
      toast.error((error as ApiError).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-2 border-t border-border pt-2">
      <div className="flex items-center gap-1 text-xs text-muted">
        <span className="mr-1">{fr.workflow.feedback.question}</span>
        {(["up", "down"] as const).map((value) => {
          const Icon = value === "up" ? ThumbsUp : ThumbsDown;
          return (
            <Button key={value} size="icon" variant="ghost" aria-label={fr.workflow.feedback[value]}
              title={fr.workflow.feedback[value]} aria-pressed={rating === value} busy={busy === value}
              disabled={busy !== null} onClick={() => void send(value)}>
              {busy !== value && <Icon aria-hidden className={rating === value ? "size-4 fill-current text-primary" : "size-4"} />}
            </Button>
          );
        })}
      </div>
      {writing && rating === "down" && (
        <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void send("down", comment.trim()); }}>
          <textarea className={fieldClass} rows={2} maxLength={1000} aria-label={fr.workflow.feedback.comment}
            placeholder={fr.workflow.feedback.placeholder} value={comment} onChange={(event) => setComment(event.target.value)} />
          <Button size="sm" type="submit" busy={busy === "comment"} disabled={!comment.trim() || busy !== null}>
            {fr.workflow.feedback.send}
          </Button>
        </form>
      )}
    </div>
  );
}

export function WorkflowReply({ id }: { id: string }) {
  const { doc, refresh, openProposal } = useWorkspace();
  const client = useQueryClient();
  const { setTab, setActive, setFamily } = useUi();
  const [clarification, setClarification] = useState("");
  const [busy, setBusy] = useState<"resume" | "cancel" | null>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const path = `/analyses/${id}`;
  const query = useQuery({
    queryKey: ["workflow", id],
    queryFn: () => api.get<Run>(path),
    refetchInterval: (query) => active(query.state.data) ? 1000 : false,
    refetchOnWindowFocus: true,
  });
  const run = query.data;
  const suggestionIds = run?.result?.suggestion_ids;
  useEffect(() => {
    if (suggestionIds?.length || run?.result?.proposal_version_id) refresh();
    if (run?.result?.summaries?.length) void client.invalidateQueries({ queryKey: ["summary", doc.id] });
  }, [suggestionIds, run?.result, refresh, client, doc.id]);

  async function update(action: "resume" | "cancel") {
    setFailure(null);
    setBusy(action);
    try {
      await api.post(`${path}/${action}`, action === "resume" ? { answer: clarification.trim() } : {});
      if (action === "resume") setClarification("");
      await query.refetch();
    } catch (error) {
      setFailure(error);
    } finally {
      setBusy(null);
    }
  }

  if (query.error) return <ErrorBanner error={query.error} onRetry={() => void query.refetch()} />;
  if (!run) return <Spinner label={fr.assistant.thinking} />;
  const waiting = run.status === "awaiting_input" && run.workflow?.interrupt;
  const plan = run.workflow?.plan ?? [];
  const result = run.result;
  return (
    <div className="space-y-3">
      {active(run) && <AnalysisProgress run={run} />}
      {plan.length > 0 && (
        <details open={active(run) || !result}>
          <summary className="font-semibold">{fr.workflow.plan}</summary>
          <ol className="space-y-1 pl-4 pt-1">
            {plan.map((step, index) => <li key={index}>{step.label} <span className="text-muted">· {step.scope}</span></li>)}
          </ol>
        </details>
      )}
      {waiting && (
        <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); if (clarification.trim()) void update("resume"); }}>
          <p>{waiting.question}</p>
          <input className={fieldClass} aria-label={fr.workflow.clarification}
            value={clarification} maxLength={1000} onChange={(event) => setClarification(event.target.value)} />
          <Button size="sm" type="submit" variant="primary" busy={busy === "resume"} disabled={!clarification.trim()}>
            {fr.workflow.continue}
          </Button>
        </form>
      )}
      {(active(run) || waiting) && (
        <Button size="sm" onClick={() => update("cancel")} busy={busy === "cancel"} disabled={run.workflow?.cancel_requested}>
          {run.workflow?.cancel_requested ? fr.workflow.cancelling : fr.workflow.cancel}
        </Button>
      )}
      {failure ? <ErrorBanner error={failure} /> : null}
      {run.status === "cancelled" && <p role="status">{fr.workflow.cancelled}</p>}
      {run.error && <Banner tone="danger">{run.error.message}</Banner>}
      {run.warnings.filter((warning) => warning.message && warning.code !== run.error?.code).map((warning, index) => (
        <Banner key={index} tone="warning">{warning.message}</Banner>
      ))}
      {run.workflow?.policy_adjustments?.map((item, index) => (
        <p className="text-xs text-muted" key={index}>{fr.workflow.adjustments[item.code] ?? item.code}</p>
      ))}
      {result?.summaries?.map((summary, index) => <SummaryContent key={index} summary={summary} />)}
      {result?.reports?.map((report, index) => <Report key={index} report={report} />)}
      {result?.answers?.map((answer, index) => (
        <div className="space-y-2" key={index}><p className="whitespace-pre-wrap">{answer.content}</p><Sources items={answer.citations} /></div>
      ))}
      {suggestionIds && suggestionIds.length > 0 && (
        <Button size="sm" onClick={() => { setFamily(null); setActive(suggestionIds[0]); setTab("suggestions"); }}>
          {fr.assistant.review(suggestionIds.length)}
        </Button>
      )}
      {result?.proposal_version_id && (
        <Button size="sm" onClick={() => openProposal(result.proposal_version_id!)}>{fr.versions.review}</Button>
      )}
      {run.status === "completed" && !result?.answers?.length && !result?.reports?.length &&
       !result?.summaries?.length && !suggestionIds?.length && !result?.proposal_version_id &&
       <p role="status">{fr.workflow.noChanges}</p>}
      {finished(run) && (
        <Feedback path={path} feedback={run.feedback}
          onChange={(feedback) => client.setQueryData<Run>(["workflow", id], (old) => old && { ...old, feedback })} />
      )}
    </div>
  );
}
