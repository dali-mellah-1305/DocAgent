import { fr } from "../../i18n/fr";

export function QualityCard({
  score,
  pending,
  testId,
}: {
  score: number | null;
  pending: number;
  testId?: string;
}) {
  return (
    <div className="quality-card">
      <div
        className="quality-ring"
        style={score === null ? undefined : {
          background: `conic-gradient(var(--score-accent) ${score}%, var(--border) 0)`,
        }}
      >
        <span data-testid={testId}>{score ?? "—"}</span>
      </div>
      <div className="min-w-0">
        <h3>{fr.health.quality}</h3>
        <p>{score === null ? fr.home.notAnalyzed : fr.health.pending(pending)}</p>
      </div>
    </div>
  );
}
