import { useQuery } from "@tanstack/react-query";
import { FileText, Files, History, House, LayoutTemplate, Plus, Settings } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { Link, useLocation } from "react-router";
import { fr } from "../i18n/fr";
import { api } from "../lib/api";
import { cn } from "../lib/format";
import type { DocumentMeta, Page } from "../types/api";
import { ProviderBadge, ThemeToggle } from "./common";

export function AppFrame({
  children,
  actions,
  center,
  navigation,
  editor = false,
  stageClassName,
}: {
  children: ReactNode;
  actions?: ReactNode;
  center?: ReactNode;
  navigation?: ReactNode;
  editor?: boolean;
  stageClassName?: string;
}) {
  const { hash, key } = useLocation();
  useEffect(() => {
    if (!hash) return;
    const frame = window.requestAnimationFrame(() => document.getElementById(hash.slice(1))?.scrollIntoView());
    return () => window.cancelAnimationFrame(frame);
  }, [hash, key]);

  return (
    <div className={cn("app-frame", editor && "app-frame--editor")}>
      <header className="app-masthead print:hidden">
        <div className="app-brand-area">
          {navigation}
          <Link to="/" className="app-brand">
            <span className="app-brand-mark"><FileText aria-hidden className="size-4" strokeWidth={1.8} /></span>
            <strong>{fr.app.name}</strong>
          </Link>
        </div>
        {center}
        <div className="app-masthead-actions">
          <ProviderBadge />
          {actions}
          {!editor && <ThemeToggle />}
        </div>
      </header>
      <div className={cn("app-stage", stageClassName)}>{children}</div>
    </div>
  );
}

export function WorkspaceNav({
  className,
  currentId,
  onVersions,
  onSettings,
}: {
  className?: string;
  currentId?: string;
  onVersions?: () => void;
  onSettings?: () => void;
}) {
  const { data } = useQuery({
    queryKey: ["documents"],
    queryFn: () => api.get<Page<DocumentMeta>>("/documents?page_size=50"),
  });
  const documents = data?.items ?? [];

  return (
    <nav className={cn("workspace-rail print:hidden", className)} aria-label={fr.workspace.navigation}>
      <h2 className="rail-heading">{fr.workspace.navigation}</h2>
      <Link className="rail-create" to="/#nouveau">
        <Plus aria-hidden className="size-4 shrink-0" />
        {fr.home.newDocument}
      </Link>
      <div className="rail-links">
        <Link to="/">
          <House aria-hidden className="size-4 shrink-0" />
          {fr.common.home}
        </Link>
        <Link to="/#recent">
          <Files aria-hidden className="size-4 shrink-0" />
          {fr.home.myDocuments}
        </Link>
        {onVersions && (
          <button type="button" onClick={onVersions}>
            <History aria-hidden className="size-4 shrink-0" />
            {fr.workspace.versionHistory}
          </button>
        )}
        {!currentId && <Link to="/#modeles">
          <LayoutTemplate aria-hidden className="size-4 shrink-0" />
          {fr.home.templates}
        </Link>}
      </div>
      {documents.length > 0 && (
        <>
          <h3 className="rail-section-label">{fr.home.recent}</h3>
          <ul className="rail-links">
            {documents.map((item) => (
              <li key={item.id}>
                <Link to={`/documents/${item.id}`} aria-current={item.id === currentId ? "page" : undefined}>
                  <FileText aria-hidden className="size-3.5 shrink-0" />
                  <span className="truncate">{item.title}</span>
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
      {onSettings && (
        <div className="rail-links rail-settings">
          <button type="button" onClick={onSettings}>
            <Settings aria-hidden className="size-4 shrink-0" />
            {fr.workspace.settings}
          </button>
        </div>
      )}
    </nav>
  );
}
