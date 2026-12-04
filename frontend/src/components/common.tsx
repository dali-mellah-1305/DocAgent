import { useQuery } from "@tanstack/react-query";
import { FlaskConical, Moon, Sun } from "lucide-react";
import { Component, type ReactNode } from "react";
import { fr } from "../i18n/fr";
import { ApiError } from "../lib/api";
import { cn } from "../lib/format";
import { useUi } from "../stores/ui";
import type { HealthSummary } from "../types/api";
import { Badge, Banner, Button } from "./ui";

const BANDS: Record<string, string> = {
  excellent: "Excellent",
  good: "Bon",
  improvable: "Améliorable",
  needs_work: "À retravailler",
  poor: "À retravailler",
};

export function HealthChip({ health, className }: { health: HealthSummary | null; className?: string }) {
  if (!health || health.global === null) {
    return <Badge className={cn("text-muted", className)}>{fr.home.notAnalyzed}</Badge>;
  }
  const tone = health.global >= 75 ? "bg-success-bg" : health.global >= 50 ? "bg-warning-bg" : "bg-danger-bg";
  return (
    <Badge className={cn(tone, className)}>
      {health.global} · {BANDS[health.band ?? ""] ?? health.band}
    </Badge>
  );
}

export function ThemeToggle() {
  const { theme, toggleTheme } = useUi();
  return (
    <Button variant="ghost" size="icon" onClick={toggleTheme} aria-label={fr.common.theme} title={fr.common.theme}>
      {theme === "dark" ? <Sun aria-hidden className="size-5" /> : <Moon aria-hidden className="size-5" />}
    </Button>
  );
}

export function useBackendReadiness() {
  return useQuery<{ checks?: { provider?: string; model?: string; agentic_enabled?: boolean } }>({
    queryKey: ["ready"],
    queryFn: async () => (await fetch("/api/v1/health/ready")).json(),
    staleTime: Infinity,
    retry: false,
  });
}

/** Fournisseur actif pour les deux configurations de démonstration. */
export function ProviderBadge() {
  const { data } = useBackendReadiness();
  const provider = data?.checks?.provider;
  if (provider !== "mock" && provider !== "gemini") return null;
  const mock = provider === "mock";
  return (
    <p role="note" className="app-provider" title={mock ? fr.mock : data?.checks?.model}>
      <FlaskConical aria-hidden className="size-4 shrink-0" />
      <span>{mock ? fr.app.simulation : "Gemini"}</span>
    </p>
  );
}

export function ErrorBanner({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const api = error instanceof ApiError ? error : null;
  return (
    <Banner tone="danger">
      <p>{api?.message ?? fr.errors.generic}</p>
      {api?.code && (
        <details className="mt-1 text-xs text-muted">
          <summary>{fr.common.details}</summary>
          <span className="font-mono">
            {api.code} · {api.requestId || "—"}
          </span>
        </details>
      )}
      {onRetry && (
        <Button size="sm" className="mt-2" onClick={onRetry}>
          {fr.common.retry}
        </Button>
      )}
    </Banner>
  );
}

export class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="p-4">
        <Banner tone="danger">
          <p>{fr.errors.boundary}</p>
          <Button size="sm" className="mt-2" onClick={() => this.setState({ failed: false })}>
            {fr.common.retry}
          </Button>
        </Banner>
      </div>
    );
  }
}
