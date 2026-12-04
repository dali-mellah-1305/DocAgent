import { useQuery } from "@tanstack/react-query";
import { CircleCheck, CircleDashed, CircleDot } from "lucide-react";
import { useState } from "react";
import { ErrorBanner, HealthChip } from "../../components/common";
import { Banner, Button, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api } from "../../lib/api";
import { dateTime } from "../../lib/format";
import { useUi } from "../../stores/ui";
import type { Family, Health, PublishCheck, Run, Template } from "../../types/api";
import { docToBlocks } from "../editor/serialization";
import { useWorkspace } from "../workspace/context";
import { QualityCard } from "./QualityCard";

const CHECK_ICON = { present: CircleCheck, partial: CircleDot, missing: CircleDashed };
const FEATURED: Family[] = ["corrections", "coherence", "missing"];

export function HealthTab() {
  const workspace = useWorkspace();
  const { setTab, setActive, setFamily } = useUi();
  const [check, setCheck] = useState<PublishCheck | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<unknown>(null);
  const { doc, suggestions } = workspace;
  const { data, error, refetch } = useQuery({
    queryKey: ["health", doc.id, doc.revision],
    queryFn: () => api.get<Health>(`/documents/${doc.id}/health`),
  });
  const analysis = useQuery({
    queryKey: ["analysis-profile", doc.last_analysis_run_id],
    queryFn: () => api.get<Run>(`/analyses/${doc.last_analysis_run_id}`),
    enabled: Boolean(doc.last_analysis_run_id),
  });
  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.get<{ items: Template[] }>("/templates"),
    staleTime: Infinity,
  });

  if (error) return <ErrorBanner error={error} onRetry={() => void refetch()} />;
  if (!data) return <Spinner label={fr.common.loading} />;
  const profile = analysis.data?.result?.document_profile;
  const type = templates.data?.items.find((template) => template.id === profile?.type)?.name;
  const headings = docToBlocks(workspace.editor.state.doc).filter((block) => block.type === "heading" && block.text);

  const openSuggestion = (id: string) => {
    setFamily(null);
    setActive(id);
    setTab("suggestions");
    const anchor = suggestions.find((item) => item.id === id)?.anchors[0];
    if (anchor) workspace.goTo(anchor.block_id, anchor.quote);
  };

  async function publishCheck() {
    setChecking(true);
    setCheckError(null);
    try {
      if (!(await workspace.flush())) return;
      setCheck(await api.get<PublishCheck>(`/documents/${doc.id}/publish-check`));
    } catch (error) {
      setCheckError(error);
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="space-y-4 text-sm">
      <QualityCard
        score={data.global}
        pending={suggestions.length}
        testId="health-score"
      />
      {data.basis.analysis_outdated && <Banner tone="warning">{fr.health.outdated}</Banner>}
      <ul className="assistant-findings empty:hidden">
        {FEATURED.map((family) => {
          const item = suggestions.find((suggestion) => suggestion.family === family);
          return item ? (
            <li key={item.id}>
              <button className="assistant-finding" data-family={family} type="button" onClick={() => openSuggestion(item.id)}>
                <strong>{fr.categories[item.category] ?? fr.families[family]}</strong>
                <span>{item.title ?? item.question?.text ?? item.explanation}</span>
              </button>
            </li>
          ) : null;
        })}
      </ul>

      {(profile || headings.length > 0) && (
        <details className="rounded-md border border-border p-2">
          <summary className="font-semibold">{fr.health.profile}</summary>
          {type && <p className="mt-2 text-xs text-muted">{fr.health.estimatedType} · {type}</p>}
          {profile?.purpose && <p className="mt-1 text-sm">{profile.purpose}</p>}
          {headings.length > 0 && (
            <ul className="mt-2 space-y-1">
              {headings.map((heading) => (
                <li key={heading.id}>
                  <Button variant="link" className="text-left" onClick={() => workspace.goTo(heading.id)}>{heading.text}</Button>
                </li>
              ))}
            </ul>
          )}
        </details>
      )}

      {data.analyzed && (
        <div className="space-y-1 text-xs text-muted">
          <HealthChip health={data} />
          <p>{dateTime(data.computed_at)} · {fr.health.analyzed}</p>
        </div>
      )}

      <ul className="health-metrics">
        {data.dimensions.map((dimension) => (
          <li key={dimension.key}>
            <div className="flex justify-between gap-2">
              <span>{dimension.label}</span>
              <span className="font-medium">{dimension.score ?? fr.health.notApplicable}</span>
            </div>
            {dimension.applicable && (
              <div
                role="meter"
                aria-label={dimension.label}
                aria-valuenow={dimension.score ?? 0}
                aria-valuemin={0}
                aria-valuemax={100}
                className="h-2 overflow-hidden rounded-full bg-surface-2"
              >
                <div className="h-full bg-primary" style={{ width: `${dimension.score}%` }} />
              </div>
            )}
            {dimension.factors.length > 0 && (
              <details className="mt-1">
                <summary className="text-xs text-muted">{fr.health.why}</summary>
                <ul className="mt-1 space-y-1 pl-3 text-xs">
                  {dimension.factors.map((factor, index) => (
                    <li key={index} className="flex items-center justify-between gap-2">
                      <span>
                        {factor.label}
                        {factor.impact ? ` (${Math.round(factor.impact)})` : ""}
                      </span>
                      {factor.suggestion_ids.length > 0 && (
                        <Button variant="link" onClick={() => openSuggestion(factor.suggestion_ids[0])}>
                          {fr.suggestions.show}
                        </Button>
                      )}
                    </li>
                  ))}
                  {dimension.tips.map((tip) => (
                    <li key={tip} className="text-muted">
                      {tip}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </li>
        ))}
      </ul>

      {data.checklist && (
        <section>
          <h3 className="mb-1 font-semibold">{fr.health.checklist}</h3>
          <ul className="space-y-1">
            {data.checklist.map((item) => {
              const Icon = CHECK_ICON[item.status];
              const question = suggestions.find((s) => s.question?.checklist_item_id === item.id);
              return (
                <li key={item.id} className="flex items-center gap-2">
                  <Icon aria-hidden className="size-4 shrink-0" />
                  <span className="flex-1">
                    {item.label} <span className="text-muted">— {fr.health[item.status]}</span>
                  </span>
                  {question && (
                    <Button variant="link" onClick={() => openSuggestion(question.id)}>
                      {fr.suggestions.show}
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      <Button className="w-full" busy={checking} onClick={publishCheck}>
        {fr.health.publish}
      </Button>
      {checkError ? <ErrorBanner error={checkError} onRetry={publishCheck} /> : null}
      {check && (
        <div className="space-y-2" aria-live="polite">
          {check.ready && <Banner tone="success">{fr.health.ready}</Banner>}
          {check.blockers.map((blocker) => (
            <Banner key={blocker.code} tone="danger">
              <span>{fr.health.blockers[blocker.code]?.(blocker.count) ?? blocker.code}</span>{" "}
              <Button
                variant="link"
                onClick={() =>
                  blocker.suggestion_ids ? openSuggestion(blocker.suggestion_ids[0]) : workspace.goTo(blocker.block_ids![0])
                }
              >
                {fr.suggestions.show}
              </Button>
            </Banner>
          ))}
          {check.warnings.map((warning) => (
            <Banner key={warning.code} tone="warning">
              {fr.health.warnings[warning.code] ?? warning.code}
            </Banner>
          ))}
        </div>
      )}
      <p className="text-xs text-muted">{data.disclaimer}</p>
    </div>
  );
}
