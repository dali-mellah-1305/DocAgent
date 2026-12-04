import { Check, Circle, CircleX, Loader2, Minus } from "lucide-react";
import { fr } from "../../i18n/fr";
import type { Run } from "../../types/api";

const ICONS = { pending: Circle, running: Loader2, completed: Check, failed: CircleX, skipped: Minus };

export function AnalysisProgress({ run }: { run: Run }) {
  return (
    <div role="status" aria-live="polite" className="mb-3 rounded-lg border border-border bg-background p-3 text-sm">
      <p className="mb-2 font-semibold">{fr.analysis.title}</p>
      <ol className="space-y-1">
        {run.steps.map((step) => {
          const Icon = ICONS[step.status as keyof typeof ICONS] ?? Circle;
          return (
            <li key={step.key} className="flex items-center gap-2">
              <Icon aria-hidden className={step.status === "running" ? "size-4 animate-spin" : "size-4"} />
              <span className="flex-1">{step.label}</span>
              <span className="text-xs text-muted">
                {fr.analysis.status[step.status as keyof typeof fr.analysis.status] ?? step.status}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
