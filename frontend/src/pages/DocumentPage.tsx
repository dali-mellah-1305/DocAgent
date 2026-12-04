import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Editor } from "@tiptap/core";
import { EditorContent, useEditorState } from "@tiptap/react";
import {
  Activity,
  Download,
  History,
  LayoutTemplate,
  List,
  MessageSquare,
  PanelLeft,
  PanelRight,
  Redo2,
  ScanText,
  Settings,
  Undo2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { AppFrame, WorkspaceNav } from "../components/AppFrame";
import { Boundary, ErrorBanner, ThemeToggle } from "../components/common";
import { Banner, Button, Dialog, fieldClass, Spinner } from "../components/ui";
import { AnalysisProgress } from "../features/analysis/AnalysisProgress";
import { useRun } from "../features/analysis/useRun";
import type { AssistantPrompt } from "../features/assistant/AssistantTab";
import { WorkspaceAssistant } from "../features/assistant/WorkspaceAssistant";
import { applyServer } from "../features/editor/applyServer";
import { setAnnotations } from "../features/editor/decorations";
import { SelectionToolbar, useEditorSelection } from "../features/editor/SelectionToolbar";
import { blocksToDoc, docToBlocks, findBlock } from "../features/editor/serialization";
import { draftKey, readDraft, type SaveState, useAutosave } from "../features/editor/useAutosave";
import { useDocEditor } from "../features/editor/useDocEditor";
import { useTargetedAction } from "../features/editor/useTargetedAction";
import { ExportDialog } from "../features/export/ExportDialog";
import { ordered } from "../features/suggestions/SuggestionPanel";
import { saveVersion, VersionsDialog } from "../features/versions/VersionsDialog";
import { useWorkspace, type Workspace, WorkspaceContext } from "../features/workspace/context";
import { MAX_ASSISTANT_WIDTH, MIN_ASSISTANT_WIDTH } from "../features/workspace/AssistantResize";
import { fr } from "../i18n/fr";
import { api, ApiError } from "../lib/api";
import { cn } from "../lib/format";
import { type PanelTab, useUi } from "../stores/ui";
import type { DocumentFull, Mutation, Page, Run, Suggestion, Template } from "../types/api";
import { ProposalReview } from "./ProposalPage";

export function DocumentPage() {
  const { id = "" } = useParams();
  const { data, error, isFetchedAfterMount } = useQuery({
    queryKey: ["document", id],
    queryFn: () => api.get<DocumentFull>(`/documents/${id}`),
    // Toujours la version du serveur à l'ouverture ; ensuite, l'éditeur est la référence.
    refetchOnMount: "always",
    staleTime: Infinity,
    gcTime: 0,
  });
  if (error) {
    return (
      <AppFrame><main className="mx-auto max-w-md space-y-3 p-8">
        <p>{fr.workspace.notFound}</p>
        <ErrorBanner error={error} />
        <Link className="text-primary underline" to="/">
          {fr.common.home}
        </Link>
      </main></AppFrame>
    );
  }
  // Un contenu en cache peut être périmé : on attend le chargement frais.
  if (!data || !isFetchedAfterMount) return <AppFrame><main><Spinner label={fr.common.loading} /></main></AppFrame>;
  return <Loaded key={data.id} initial={data} />;
}

function Loaded({ initial }: { initial: DocumentFull }) {
  const client = useQueryClient();
  const documentId = initial.id;
  const documentKey = useMemo(() => ["document", documentId], [documentId]);
  // Même clé que DocumentPage : lecture du cache, sans nouveau chargement automatique.
  const { data: doc = initial } = useQuery({
    queryKey: documentKey,
    queryFn: () => api.get<DocumentFull>(`/documents/${documentId}`),
    enabled: false,
  });
  const { activeId, setActive, setTab, setPanelOpen, setFamily } = useUi();
  const [runId, setRunId] = useState<string | null>(null);
  const [analysisNotice, setAnalysisNotice] = useState<{ tone: "warning" | "danger"; text: string } | null>(null);
  const [proposalVersion, setProposalVersion] = useState<string | null>(null);
  const [draft, setDraft] = useState(() => {
    const stored = readDraft(documentId);
    return stored && stored.revision === initial.revision ? stored : null;
  });

  const editorRef = useRef<Editor | null>(null);
  const touchRef = useRef(() => {});
  const editor = useDocEditor(
    initial.blocks,
    initial.language ?? "fr",
    () => touchRef.current(),
    (id) => {
      setFamily(null);
      setTab("suggestions");
      setActive(id);
    },
  );
  editorRef.current = editor;

  // Ne recrée jamais l'entrée : après le départ de la page, elle contiendrait des blocs périmés.
  const patchMeta = useCallback(
    (patch: Partial<DocumentFull>) =>
      client.setQueryData<DocumentFull>(documentKey, (old) => (old ? { ...old, ...patch } : old)),
    [client, documentKey],
  );

  const refresh = useCallback(() => {
    for (const key of ["suggestions", "health", "versions"]) {
      void client.invalidateQueries({ queryKey: [key, documentId] });
    }
    void client.invalidateQueries({ queryKey: ["documents"] });
  }, [client, documentId]);

  const getBlocks = useCallback(() => {
    const current = editorRef.current;
    return current && !current.isDestroyed ? docToBlocks(current.state.doc) : null;
  }, []);
  const autosave = useAutosave(documentId, initial.revision, getBlocks, (saved) => {
    patchMeta({ revision: saved.revision, updated_at: saved.updated_at });
    void client.invalidateQueries({ queryKey: ["suggestions", documentId] });
  });
  touchRef.current = autosave.touch;

  const suggestionsQuery = useQuery({
    queryKey: ["suggestions", documentId],
    queryFn: () => api.get<Page<Suggestion>>(`/documents/${documentId}/suggestions?page_size=100`),
  });
  const suggestions = useMemo(() => suggestionsQuery.data?.items ?? [], [suggestionsQuery.data]);

  useEffect(() => {
    if (editor && !editor.isDestroyed) setAnnotations(editor.view, { suggestions, activeId });
  }, [editor, suggestions, activeId]);

  const goTo = useCallback(
    (blockId: string) => {
      if (!editor) return;
      const found = findBlock(editor.state.doc, blockId);
      if (!found) return;
      if (!window.matchMedia(WIDE_WORKSPACE).matches) setPanelOpen(false);
      const element = editor.view.nodeDOM(found.pos) as HTMLElement | null;
      const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      element?.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
      if (!calm) element?.animate([{ backgroundColor: "var(--primary-soft)" }, {}], { duration: 900 });
    },
    [editor, setPanelOpen],
  );

  const reload = useCallback(async () => {
    const fresh = await api.get<DocumentFull>(`/documents/${documentId}`);
    editor?.commands.setContent(blocksToDoc(fresh.blocks), { emitUpdate: false });
    autosave.sync(fresh.revision, true);
    patchMeta(fresh);
    refresh();
  }, [editor, documentId, autosave.sync, patchMeta, refresh]);

  const mutate = useCallback(
    async (request: () => Promise<Mutation>) => {
      if (!editor || !(await autosave.flush())) return null;
      editor.setEditable(false, false);
      try {
        const result = await request();
        applyServer(editor, result.document);
        autosave.sync(result.document.revision);
        patchMeta({
          revision: result.document.revision,
          health: result.health_score.global === null ? doc.health : { ...doc.health!, global: result.health_score.global },
        });
        refresh();
        return result;
      } finally {
        editor.setEditable(true, false);
      }
    },
    [editor, autosave.flush, autosave.sync, patchMeta, refresh, doc.health],
  );

  const analysisDone = useCallback(
    async (run: Run) => {
      setRunId(null);
      if (run.status === "failed") {
        setAnalysisNotice({ tone: "danger", text: run.error?.message ?? fr.analysis.failed });
        return;
      }
      try {
        // Seules les métadonnées changent. Le document en cours d'édition reste dans TipTap.
        const { blocks: _ignored, ...meta } = await api.get<DocumentFull>(`/documents/${documentId}`);
        patchMeta(meta);
      } catch (error) {
        setAnalysisNotice({ tone: "warning", text: (error as ApiError).message });
        refresh();
        return;
      }
      refresh();
      if (run.status === "partial") setAnalysisNotice({ tone: "warning", text: fr.analysis.partial });
      else toast.success(fr.analysis.done(run.result?.suggestion_counts?.total ?? 0));
    },
    [documentId, patchMeta, refresh],
  );
  const { run, running } = useRun(runId, analysisDone);

  const analyze = useCallback(async (family?: "coherence" | "corrections") => {
    if (running) return;
    try {
      if (!(await autosave.flush())) return;
      setAnalysisNotice(null);
      setTab(family ? "suggestions" : "health");
      setFamily(family ?? null);
      setPanelOpen(true);
      const started = await api.post<{ run_id: string }>(`/documents/${documentId}/analyses`);
      setRunId(started.run_id);
    } catch (error) {
      setAnalysisNotice({ tone: "danger", text: (error as ApiError).message });
    }
  }, [running, autosave.flush, documentId, setTab, setPanelOpen, setFamily]);

  if (!editor) return <AppFrame><main><Spinner label={fr.common.loading} /></main></AppFrame>;

  const workspace: Workspace = {
    doc,
    editor,
    suggestions,
    suggestionsError: suggestionsQuery.error,
    flush: autosave.flush,
    mutate,
    reload,
    refresh,
    goTo,
    analyze: () => void analyze(),
    analyzeFamily: (family) => void analyze(family),
    analyzing: running,
    openProposal: setProposalVersion,
  };

  return (
    <WorkspaceContext.Provider value={workspace}>
      <Shell status={autosave.status} patchMeta={patchMeta} sync={autosave.sync}>
        {draft && (
          <Banner tone="warning">
            {fr.save.recovered}{" "}
            <Button
              variant="link"
              onClick={() => {
                editor.commands.setContent(blocksToDoc(draft.blocks), { emitUpdate: true });
                setDraft(null);
              }}
            >
              {fr.save.restore}
            </Button>{" "}
            <Button
              variant="link"
              onClick={() => {
                localStorage.removeItem(draftKey(documentId));
                setDraft(null);
              }}
            >
              {fr.common.delete}
            </Button>
          </Banner>
        )}
        {run && running && <AnalysisProgress run={run} />}
        {analysisNotice && <Banner tone={analysisNotice.tone}>
          {analysisNotice.text}{" "}
          <Button variant="link" onClick={workspace.analyze}>{fr.common.retry}</Button>
        </Banner>}
      </Shell>
      <Dialog open={proposalVersion !== null} onClose={() => setProposalVersion(null)} title={fr.proposal.title} wide>
        {proposalVersion && <ProposalReview
          key={proposalVersion}
          id={documentId}
          versionId={proposalVersion}
          beforeApply={autosave.flush}
          finish={async (action) => {
            setProposalVersion(null);
            if (action === "restore") await reload();
            else refresh();
          }}
        />}
      </Dialog>
      <Dialog open={autosave.status === "conflict"} onClose={() => {}} title={fr.save.conflictTitle}>
        <p className="mb-4 text-sm">{fr.save.conflictText}</p>
        <div className="flex flex-wrap justify-end gap-2">
          <Button onClick={() => void reload()}>{fr.save.reload}</Button>
          <Button variant="primary" onClick={() => void autosave.overwrite()}>
            {fr.save.overwrite}
          </Button>
        </div>
      </Dialog>
    </WorkspaceContext.Provider>
  );
}

const SAVE_DOT: Record<SaveState, string> = {
  saved: "bg-success",
  saving: "bg-warning",
  dirty: "bg-warning",
  offline: "bg-danger",
  error: "bg-danger",
  conflict: "bg-danger",
};

const WIDE_WORKSPACE = "(min-width: 920px)";

function Shell({
  status,
  patchMeta,
  sync,
  children,
}: {
  status: SaveState;
  patchMeta: (patch: Partial<DocumentFull>) => void;
  sync: (revision: number) => void;
  children: React.ReactNode;
}) {
  const client = useQueryClient();
  const workspace = useWorkspace();
  const { doc, editor, suggestions } = workspace;
  const { setTab, panelOpen, setPanelOpen, activeId, setActive, family } = useUi();
  const [navOpen, setNavOpen] = useState(false);
  const [railCollapsed, setRailCollapsed] = useState(false);
  const [assistantWidth, setAssistantWidth] = useState(290);
  const [dialog, setDialog] = useState<"versions" | "export" | "settings" | null>(null);
  const [title, setTitle] = useState(doc.title);
  const [prompt, setPrompt] = useState<AssistantPrompt | null>(null);
  const assistantTrigger = useRef<HTMLButtonElement>(null);
  const targeted = useTargetedAction(() => openTab("assistant"));
  useEditorSelection();
  useEffect(() => setTitle(doc.title), [doc.title]);
  useEffect(() => {
    const viewport = window.matchMedia(WIDE_WORKSPACE);
    const update = () => {
      setPanelOpen(viewport.matches);
      setNavOpen(false);
    };
    update();
    viewport.addEventListener("change", update);
    return () => viewport.removeEventListener("change", update);
  }, [setPanelOpen]);

  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.get<{ items: Template[] }>("/templates"),
    staleTime: Infinity,
  });

  async function patchDocument(patch: { title?: string; template_id?: string }) {
    try {
      if (!(await workspace.flush())) return;
      const result = await api.patch<{ revision: number; title: string; template_id: string | null }>(
        `/documents/${doc.id}`,
        { revision: client.getQueryData<DocumentFull>(["document", doc.id])?.revision ?? doc.revision, ...patch },
      );
      sync(result.revision);
      patchMeta(result);
      workspace.refresh();
    } catch (error) {
      toast.error((error as ApiError).message);
    }
  }

  function openTab(next: PanelTab) {
    setTab(next);
    setPanelOpen(true);
  }

  function ask(text = "") {
    openTab("assistant");
    setPrompt((previous) => ({ key: (previous?.key ?? 0) + 1, text, selection: useUi.getState().selection }));
  }

  function closeAssistant() {
    setPanelOpen(false);
    window.requestAnimationFrame(() => assistantTrigger.current?.focus());
  }

  function toggleNavigation() {
    if (window.matchMedia(WIDE_WORKSPACE).matches) setRailCollapsed((current) => !current);
    else setNavOpen((current) => !current);
  }

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const command = event.ctrlKey || event.metaKey;
      const typing = (event.target as HTMLElement).closest("input, textarea, select, [contenteditable=true]");
      if (command && !event.shiftKey && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void saveVersion(doc.id, workspace.flush).then(() => workspace.refresh());
      } else if (command && event.shiftKey && event.key.toLowerCase() === "a") {
        event.preventDefault();
        workspace.analyze();
      } else if (event.altKey && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
        event.preventDefault();
        const list = ordered(suggestions, family);
        if (!list.length) return;
        const index = list.findIndex((s) => s.id === activeId);
        const step = event.key === "ArrowDown" ? 1 : -1;
        const next = list[index < 0 ? 0 : (index + step + list.length) % list.length];
        openTab("suggestions");
        setActive(next.id);
        workspace.goTo(next.anchors[0].block_id);
      } else if (command && event.key === "/") {
        event.preventDefault();
        ask();
      } else if (event.key === "?" && !typing) {
        setDialog("settings");
      } else if (event.key === "Escape") {
        setNavOpen(false);
        if (!window.matchMedia(WIDE_WORKSPACE).matches && !document.querySelector('[role="dialog"]')) {
          setPanelOpen(false);
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const navigationVisible = window.matchMedia(WIDE_WORKSPACE).matches ? !railCollapsed : navOpen;
  const railLabel = navigationVisible ? fr.workspace.hideNavigation : fr.workspace.showNavigation;
  const assistantLabel = panelOpen ? fr.workspace.hideAssistant : fr.workspace.showAssistant;

  return (
    <>
      <AppFrame
        editor
        stageClassName={cn("workbench", railCollapsed && "workbench--rail-collapsed")}
        navigation={
          <Button variant="ghost" size="icon" aria-label={railLabel} title={railLabel}
            aria-expanded={navigationVisible} onClick={toggleNavigation}>
            <PanelLeft aria-hidden className="size-4" />
          </Button>
        }
        center={
          <div className="workbench-title">
            <input
              aria-label={fr.workspace.titleLabel}
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
              onBlur={() => title.trim() && title !== doc.title && void patchDocument({ title: title.trim() })}
              onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
            />
            <p role="status" className="workbench-save" data-testid="save-state">
              <span aria-hidden className={cn("size-2 shrink-0 rounded-full", SAVE_DOT[status])} />
              {status === "conflict" ? fr.save.error : fr.save[status]}
            </p>
          </div>
        }
        actions={
          <>
            <Button ref={assistantTrigger} variant="ghost" size="icon" aria-label={assistantLabel} title={assistantLabel}
              aria-expanded={panelOpen} onClick={() => panelOpen ? closeAssistant() : openTab("assistant")}>
              <PanelRight aria-hidden className="size-4" />
            </Button>
            <Button variant="primary" onClick={() => setDialog("export")}>
              <Download aria-hidden className="size-4" />
              {fr.workspace.export}
            </Button>
          </>
        }
      >
        <WorkspaceNav
          currentId={doc.id}
          className={cn("workbench-rail", navOpen && "is-open")}
          onVersions={() => { setNavOpen(false); setDialog("versions"); }}
          onSettings={() => { setNavOpen(false); setDialog("settings"); }}
        />
        {navOpen && <button type="button" aria-label={fr.workspace.hideNavigation}
          className="workbench-scrim print:hidden" onClick={() => setNavOpen(false)} />}

        <div
          className={cn("workbench-body", !panelOpen && "workbench-body--editor-only")}
          style={{ "--assistant-width": `${assistantWidth}px` } as React.CSSProperties}
        >
          <main className="editor-paper">
            <div className="editor-tools print:hidden">
              <BlockFormatting />
              <div className="editor-secondary" role="group" aria-label={fr.workspace.documentTools}>
                <label className="editor-template">
                  <span className="sr-only">{fr.workspace.templateLabel}</span>
                  <LayoutTemplate aria-hidden className="size-4 shrink-0" />
                  <select
                    className={fieldClass}
                    value={doc.template_id ?? ""}
                    onChange={(event) => void patchDocument({ template_id: event.target.value })}
                  >
                    <option value="">{fr.home.noTemplate}</option>
                    {templates.data?.items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                  </select>
                </label>
                <Button variant="ghost" size="sm" onClick={() => setDialog("versions")}>
                  <History aria-hidden className="size-4" />
                  <span>{fr.workspace.versions}</span>
                </Button>
              </div>
            </div>
            <div className="editor-scroll">
              <div className="editor-page paper">
                <div className="mx-auto mb-4 max-w-[72ch] space-y-2 empty:hidden print:hidden">{children}</div>
                <Boundary>
                  <EditorContent editor={editor} />
                  <SelectionToolbar targeted={targeted} ask={ask} />
                </Boundary>
              </div>
            </div>
          </main>

          <WorkspaceAssistant
            visible={panelOpen}
            width={assistantWidth}
            resize={(width) => setAssistantWidth(Math.max(MIN_ASSISTANT_WIDTH, Math.min(width, MAX_ASSISTANT_WIDTH)))}
            close={closeAssistant}
            prompt={prompt}
            targeted={targeted}
            ask={ask}
          />
        </div>

        <div className="workbench-mobile print:hidden md:hidden">
          <Button variant="ghost" size="lg" busy={workspace.analyzing} onClick={workspace.analyze}>
            <ScanText aria-hidden className="size-4" /> {fr.workspace.analyze}
          </Button>
          <Button variant="ghost" size="lg" onClick={() => openTab("suggestions")}>
            <Activity aria-hidden className="size-4" />
            {suggestions.length}
            <span className="sr-only">{fr.tabs.suggestions}</span>
          </Button>
          <Button variant="ghost" size="lg" onClick={() => ask()} aria-label={fr.tabs.assistant}>
            <MessageSquare aria-hidden className="size-5" />
          </Button>
          <Button variant="ghost" size="lg" onClick={() => setDialog("settings")} aria-label={fr.workspace.settings}>
            <Settings aria-hidden className="size-5" />
          </Button>
        </div>
      </AppFrame>

      <VersionsDialog open={dialog === "versions"} onClose={() => setDialog(null)} />
      <ExportDialog open={dialog === "export"} onClose={() => setDialog(null)} />
      <Dialog open={dialog === "settings"} onClose={() => setDialog(null)} title={fr.workspace.settings}>
        <div className="mb-4 flex items-center justify-between rounded-md border border-border px-3 py-1 text-sm">
          <span>{fr.workspace.theme}</span>
          <ThemeToggle />
        </div>
        <details>
          <summary className="mb-2 text-sm font-semibold">{fr.shortcuts.title}</summary>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            {fr.shortcuts.items.map(([keys, label]) => (
              <div key={keys} className="contents">
                <dt className="font-mono">{keys}</dt>
                <dd>{label}</dd>
              </div>
            ))}
          </dl>
        </details>
      </Dialog>
    </>
  );
}

function BlockFormatting() {
  const { editor } = useWorkspace();
  const { value, undo, redo } = useEditorState({
    editor,
    selector: ({ editor: current }) => {
      const node = current.state.selection.$from.parent;
      const value = node.type.name === "heading" ? `heading-${node.attrs.level}`
        : node.type.name === "listItem" ? (node.attrs.ordered ? "ordered" : "list") : node.type.name;
      return { value, undo: current.can().undo(), redo: current.can().redo() };
    },
  });

  function change(next: string) {
    const chain = editor.chain().focus();
    const blockId = editor.state.selection.$from.parent.attrs.blockId;
    if (next.startsWith("heading")) chain.setNode("heading", { blockId, level: Number(next.slice(-1)) });
    else if (next === "list" || next === "ordered") chain.setNode("listItem", { blockId, ordered: next === "ordered" });
    else chain.setNode(next, { blockId });
    chain.run();
  }

  return (
    <div role="group" aria-label={fr.workspace.formatting} className="editor-format">
      <label>
        <span className="sr-only">{fr.workspace.blockType}</span>
        <select className={fieldClass} value={value} onChange={(event) => change(event.target.value)}>
          <option value="paragraph">{fr.workspace.paragraph}</option>
          {[1, 2, 3].map((level) => (
            <option key={level} value={`heading-${level}`}>{fr.workspace.heading(level)}</option>
          ))}
          <option value="list">{fr.workspace.list}</option>
          <option value="ordered">{fr.workspace.orderedList}</option>
          <option value="quote">{fr.workspace.quote}</option>
          {value === "codeBlock" && <option value="codeBlock">Code</option>}
          {value === "tableBlock" && <option value="tableBlock">Tableau</option>}
        </select>
      </label>
      <div className="editor-formats">
        {[1, 2].map((level) => (
          <button
            key={level}
            type="button"
            aria-label={fr.workspace.heading(level)}
            title={fr.workspace.heading(level)}
            aria-pressed={value === `heading-${level}`}
            onClick={() => change(`heading-${level}`)}
          >
            H{level}
          </button>
        ))}
        <button
          type="button"
          aria-label={fr.workspace.list}
          title={fr.workspace.list}
          aria-pressed={value === "list"}
          onClick={() => change("list")}
        >
          <List aria-hidden className="size-4" />
        </button>
      </div>
      <div className="editor-formats editor-history">
        <button
          type="button"
          aria-label={fr.workspace.undo}
          title={fr.workspace.undo}
          disabled={!undo}
          onClick={() => editor.chain().focus().undo().run()}
        >
          <Undo2 aria-hidden className="size-4" />
        </button>
        <button
          type="button"
          aria-label={fr.workspace.redo}
          title={fr.workspace.redo}
          disabled={!redo}
          onClick={() => editor.chain().focus().redo().run()}
        >
          <Redo2 aria-hidden className="size-4" />
        </button>
      </div>
    </div>
  );
}
