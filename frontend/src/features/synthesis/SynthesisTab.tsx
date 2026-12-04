import { useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { toast } from "sonner";
import { ErrorBanner } from "../../components/common";
import { Banner, Button, fieldClass, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, ApiError } from "../../lib/api";
import type { Run, Template } from "../../types/api";
import { useRun } from "../analysis/useRun";
import { useWorkspace } from "../workspace/context";
import { ExtractionPanel } from "./ExtractionPanel";
import type { SummaryState } from "./useSummary";

const SECTIONS = ["executive_summary", "key_points", "decisions", "actions", "open_questions", "caveats"] as const;

export function SynthesisTab({ state }: { state: SummaryState }) {
  const workspace = useWorkspace();
  const { doc } = workspace;
  const [template, setTemplate] = useState(doc.template_id ?? "meeting_minutes");
  const [runId, setRunId] = useState<string | null>(null);
  const { query: summaryQuery, generation } = state;
  const busy = generation.isPending;
  const dropped = generation.data?.dropped_items ?? 0;
  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.get<{ items: Template[] }>("/templates"),
    staleTime: Infinity,
  });

  const done = useCallback(
    (run: Run) => {
      setRunId(null);
      const version = run.result?.proposal_version_id;
      if (version) workspace.openProposal(version);
      else toast.error(run.error?.message ?? fr.errors.generic);
    },
    [workspace],
  );
  const { running } = useRun(runId, done);

  async function restructure() {
    try {
      if (!(await workspace.flush())) return;
      const result = await api.post<{ run_id: string }>(`/documents/${doc.id}/restructure`, { template_id: template });
      setRunId(result.run_id);
    } catch (error) {
      toast.error((error as ApiError).message);
    }
  }

  const summary = summaryQuery.data?.summary;

  return (
    <div className="space-y-4 text-sm">
      <section className="space-y-2 rounded-lg border border-border bg-background p-3">
        <h2 className="font-semibold">{fr.synthesis.restructure}</h2>
        <label className="block">
          <span className="sr-only">{fr.workspace.templateLabel}</span>
          <select className={fieldClass} value={template} onChange={(event) => setTemplate(event.target.value)}>
            {templates.data?.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <Button busy={running} disabled={!templates.data} onClick={restructure}>
          {running ? fr.synthesis.restructuring : fr.synthesis.restructureStart}
        </Button>
        <ExtractionPanel key={template} template={templates.data?.items.find((item) => item.id === template)} />
      </section>

      <Button variant="primary" busy={busy} onClick={() => generation.mutate()}>
        {summary ? fr.synthesis.regenerate : fr.synthesis.generate}
      </Button>
      {generation.error ? <ErrorBanner error={generation.error} onRetry={() => generation.mutate()} /> : null}
      {summaryQuery.error && !generation.error ? <ErrorBanner error={summaryQuery.error} onRetry={() => void summaryQuery.refetch()} /> : null}
      {dropped > 0 && <Banner tone="info">{fr.synthesis.dropped(dropped)}</Banner>}
      {summaryQuery.isLoading && <Spinner label={fr.common.loading} />}
      {busy && <Spinner label={fr.synthesis.generating} />}
      {!summary && !busy && !summaryQuery.isLoading && <p className="text-muted">{fr.synthesis.empty}</p>}

      {summary &&
        SECTIONS.map((section) => {
          const items = summary[section];
          return items?.length ? (
            <section key={section}>
              <h3 className="mb-1 font-semibold">{fr.synthesis.sections[section]}</h3>
              <ul className="list-disc space-y-1 pl-5">
                {items.map((item, index) => (
                  <li key={index}>
                    {item.text}
                    {section === "actions" && (
                      <span className="text-muted">
                        {" "}
                        — {fr.synthesis.owner} : {item.owner ?? fr.synthesis.unspecified} · {fr.synthesis.due} :{" "}
                        {item.due ?? fr.synthesis.unspecified}
                      </span>
                    )}{" "}
                    {item.source_block_ids[0] && (
                      <Button variant="link" onClick={() => workspace.goTo(item.source_block_ids[0])}>
                        {fr.synthesis.source}
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ) : null;
        })}
    </div>
  );
}
