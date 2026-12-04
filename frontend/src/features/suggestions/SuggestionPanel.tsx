import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ErrorBanner } from "../../components/common";
import { Banner, Button, Dialog, fieldClass, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, ApiError } from "../../lib/api";
import { useUi } from "../../stores/ui";
import type { Family, Mutation, Page, Suggestion } from "../../types/api";
import { useWorkspace } from "../workspace/context";
import { SuggestionCard } from "./SuggestionCard";

const FAMILIES: Family[] = ["coherence", "missing", "corrections", "clarity", "structure"];
const SEVERITY_ORDER = { critical: 0, warning: 1, info: 2 };
type ReviewState = keyof typeof fr.suggestions.reviewStates;

/** Ordre d'affichage : gravité, puis famille. Partagé avec la navigation clavier. */
export function ordered(suggestions: Suggestion[], family: Family | null): Suggestion[] {
  return suggestions
    .filter((s) => !family || s.family === family)
    .sort(
      (a, b) =>
        SEVERITY_ORDER[a.severity] - SEVERITY_ORDER[b.severity] ||
        FAMILIES.indexOf(a.family) - FAMILIES.indexOf(b.family),
    );
}

export function SuggestionPanel() {
  const workspace = useWorkspace();
  const { family, setFamily } = useUi();
  const [busy, setBusy] = useState(false);
  const [state, setState] = useState<ReviewState>("pending");
  const [confirm, setConfirm] = useState<string[] | null>(null);
  const [historyPage, setHistoryPage] = useState(1);
  const { suggestions, doc } = workspace;
  const visible = ordered(suggestions, family);
  const batchable = visible.filter((s) => s.kind === "replace" || s.kind === "delete");
  const analyzed = Boolean(doc.last_analysis_run_id);
  const history = useQuery({
    queryKey: ["suggestions", doc.id, state, historyPage],
    queryFn: () => api.get<Page<Suggestion>>(
      `/documents/${doc.id}/suggestions?status=${state}&page=${historyPage}&page_size=25`),
    enabled: state !== "pending",
  });

  async function acceptAll() {
    if (!confirm) return;
    setBusy(true);
    try {
      const result = await workspace.mutate(() =>
        api.post<Mutation>(`/documents/${doc.id}/suggestions/batch`, {
          action: "accept",
          suggestion_ids: confirm,
        }),
      );
      if (!result) {
        setConfirm(null);
        return;
      }
      const applied = result.results?.filter((r) => r.outcome === "applied").length ?? 0;
      setConfirm(null);
      const backup = result.backup_version_id;
      toast.success(fr.suggestions.batchDone(applied), {
        duration: 8000,
        action: backup
          ? {
              label: fr.suggestions.undo,
              onClick: async () => {
                try {
                  if (!(await workspace.flush())) return;
                  await api.post(`/documents/${doc.id}/versions/${backup}/restore`);
                  await workspace.reload();
                } catch (error) {
                  toast.error((error as ApiError).message);
                }
              },
            }
          : undefined,
      });
    } catch (error) {
      toast.error((error as ApiError).message);
      workspace.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <label className="review-status">
        <span>{fr.suggestions.decisionHistory}</span>
        <select className={fieldClass} value={state} onChange={(event) => {
          setHistoryPage(1);
          setState(event.target.value as ReviewState);
        }}>
          {Object.entries(fr.suggestions.reviewStates).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      {state !== "pending" ? (
        <>
          {history.error ? <ErrorBanner error={history.error} onRetry={() => void history.refetch()} /> : null}
          {history.isLoading && <Spinner label={fr.common.loading} />}
          {history.data?.total === 0 && <p className="text-sm text-muted">{fr.suggestions.noDecision}</p>}
          <ul className="divide-y divide-border">
            {history.data?.items.map((item) => (
              <li key={item.id} className="space-y-1 py-2 text-sm">
                <p className="font-semibold">{item.title ?? fr.categories[item.category] ?? item.category}</p>
                <p className="break-words text-muted">{item.explanation}</p>
                {state !== "stale" && item.anchors[0] && (
                  <Button variant="link" onClick={() => workspace.goTo(item.anchors[0].block_id, item.anchors[0].quote)}>
                    {fr.suggestions.show}
                  </Button>
                )}
              </li>
            ))}
          </ul>
          {history.data && history.data.total > history.data.page_size && (
            <div className="flex justify-between">
              <Button size="sm" disabled={historyPage === 1} onClick={() => setHistoryPage(historyPage - 1)}>{fr.common.previous}</Button>
              <Button size="sm" disabled={history.data.page * history.data.page_size >= history.data.total}
                onClick={() => setHistoryPage(historyPage + 1)}>{fr.common.next}</Button>
            </div>
          )}
        </>
      ) : (
      <>
      {workspace.suggestionsError ? <ErrorBanner error={workspace.suggestionsError} onRetry={workspace.refresh} /> : null}
      {doc.flags?.injection_suspected && <Banner tone="warning">{fr.workspace.injection}</Banner>}

      {suggestions.length > 0 && (
        <div className="flex flex-wrap gap-1">
          <Button size="sm" variant={family ? "secondary" : "primary"} aria-pressed={!family} onClick={() => setFamily(null)}>
            {fr.suggestions.all} {suggestions.length}
          </Button>
          {FAMILIES.map((key) => {
            const count = suggestions.filter((s) => s.family === key).length;
            return count ? (
              <Button
                key={key}
                size="sm"
                variant={family === key ? "primary" : "secondary"}
                aria-pressed={family === key}
                onClick={() => setFamily(family === key ? null : key)}
              >
                {fr.families[key]} {count}
              </Button>
            ) : null;
          })}
        </div>
      )}

      {batchable.length > 1 && (
        <Button className="w-full" busy={busy} onClick={() => setConfirm(batchable.map((s) => s.id))}>
          {fr.suggestions.acceptAll(family ? fr.families[family] : fr.suggestions.direct, batchable.length)}
        </Button>
      )}

      {!suggestions.length && (
        <div className="space-y-2 rounded-lg border border-dashed border-border p-4 text-center text-sm text-muted">
          <p>{analyzed ? fr.suggestions.empty : fr.suggestions.never}</p>
          <Button variant="primary" busy={workspace.analyzing} onClick={workspace.analyze}>
            {analyzed ? fr.suggestions.rerun : fr.workspace.analyze}
          </Button>
        </div>
      )}
      {suggestions.length > 0 && !visible.length && (
        <p role="status" className="text-sm text-muted">
          {family === "coherence" ? fr.suggestions.noCoherence : fr.suggestions.empty}
        </p>
      )}

      <ul className="space-y-2">
        {visible.map((suggestion) => (
          <SuggestionCard key={suggestion.id} suggestion={suggestion} />
        ))}
      </ul>
      </>
      )}
      <Dialog open={Boolean(confirm)} onClose={() => { if (!busy) setConfirm(null); }} title={fr.suggestions.batchTitle}>
        <p className="mb-4 text-sm">{fr.suggestions.batchBody(confirm?.length ?? 0)}</p>
        <div className="flex justify-end gap-2">
          <Button disabled={busy} onClick={() => setConfirm(null)}>{fr.common.cancel}</Button>
          <Button variant="primary" busy={busy} onClick={acceptAll}>{fr.suggestions.apply}</Button>
        </div>
      </Dialog>
    </div>
  );
}
