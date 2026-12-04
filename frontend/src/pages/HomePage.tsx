import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardPaste, FileCheck2, FileText, LogOut, Search, Trash2, Upload } from "lucide-react";
import { useState } from "react";
import { useDropzone } from "react-dropzone";
import { Link, useNavigate } from "react-router";
import { toast } from "sonner";
import { AppFrame, WorkspaceNav } from "../components/AppFrame";
import { ErrorBanner, HealthChip } from "../components/common";
import { Button, Dialog, fieldClass, Spinner } from "../components/ui";
import { EXAMPLE_CONTENT, EXAMPLE_TITLE } from "../features/documents/example";
import { fr } from "../i18n/fr";
import { api, ApiError, session } from "../lib/api";
import { cn, timeAgo } from "../lib/format";
import type { DocumentFull, DocumentMeta, Page, Template } from "../types/api";

export function HomePage() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const [content, setContent] = useState("");
  const [title, setTitle] = useState("");
  const [template, setTemplate] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("-updated_at");
  const [removing, setRemoving] = useState<DocumentMeta | null>(null);
  const [creationError, setCreationError] = useState<unknown>(null);

  const templates = useQuery({
    queryKey: ["templates"],
    queryFn: () => api.get<{ items: Template[] }>("/templates"),
    staleTime: Infinity,
  });
  const documents = useQuery({
    queryKey: ["documents", "home", search, sort],
    queryFn: () =>
      api.get<Page<DocumentMeta>>(`/documents?page_size=50&sort=${sort}${search ? `&q=${encodeURIComponent(search)}` : ""}`),
  });

  async function open(name: string, request: () => Promise<DocumentFull & { import_report?: { warnings: string[] } }>) {
    setBusy(name);
    setCreationError(null);
    try {
      const created = await request();
      const warnings = created.import_report?.warnings ?? [];
      if (warnings.length) toast.warning(`${fr.home.importWarnings} : ${warnings.join(" · ")}`);
      await client.invalidateQueries({ queryKey: ["documents"] });
      await navigate(`/documents/${created.id}`);
    } catch (error) {
      setCreationError(error);
    } finally {
      setBusy(null);
    }
  }

  const create = (name: string, body: Record<string, unknown>) =>
    open(name, () => api.post<DocumentFull>("/documents", body));

  const dropzone = useDropzone({
    multiple: false,
    noClick: true,
    noKeyboard: true,
    maxSize: 10 * 1024 * 1024,
    accept: {
      "text/plain": [".txt"],
      "text/markdown": [".md"],
      "application/pdf": [".pdf"],
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
    },
    onDropRejected: () => setCreationError(new ApiError(415, "IMPORT_FILE", fr.home.formats)),
    onDropAccepted: ([file]) => {
      const form = new FormData();
      form.append("file", file);
      if (template) form.append("template_id", template);
      void open("import", () => api.post<DocumentFull>("/documents/import", form));
    },
  });

  async function remove() {
    if (!removing) return;
    try {
      await api.delete(`/documents/${removing.id}`);
      await client.invalidateQueries({ queryKey: ["documents"] });
    } catch (error) {
      toast.error((error as ApiError).message);
    }
    setRemoving(null);
  }

  function logout() {
    session.clear();
    client.clear();
    void navigate("/login");
  }

  return (
    <AppFrame
      stageClassName="workspace-layout"
      actions={
        <Button variant="ghost" size="icon" onClick={logout} aria-label={fr.common.logout} title={fr.common.logout}>
          <LogOut aria-hidden className="size-4" />
        </Button>
      }
    >
      <WorkspaceNav className="library-rail" />
      <main className="library">
        <div className="stage-header">
          <h1>{fr.home.question}</h1>
          <label className="library-template" id="modeles">
            <span>{fr.home.template}</span>
            <select className={fieldClass} value={template} onChange={(event) => setTemplate(event.target.value)}>
              <option value="">{fr.home.noTemplate}</option>
              {templates.data?.items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
            </select>
          </label>
        </div>
        <div className="library-body">
          {creationError ? <ErrorBanner error={creationError} /> : null}
          <div className="library-creation" id="nouveau">
            <form
              className="paper creation-card paste-card"
              onSubmit={(event) => {
                event.preventDefault();
                void create("paste", { title, content, format: "auto", template_id: template || null });
              }}
            >
              <div className="creation-heading">
                <span className="feature-icon"><ClipboardPaste aria-hidden className="size-4" /></span>
                <h2>{fr.home.paste}</h2>
              </div>
              <input
                className={fieldClass}
                aria-label={fr.home.pasteTitle}
                placeholder={fr.home.pasteTitle}
                maxLength={200}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
              />
              <textarea
                className={cn(fieldClass, "min-h-25 flex-1")}
                aria-label={fr.home.paste}
                placeholder={fr.home.pastePlaceholder}
                value={content}
                onChange={(event) => setContent(event.target.value)}
              />
              <Button type="submit" variant="primary" busy={busy === "paste"} disabled={!content.trim()} className="self-start">
                {fr.home.create}
              </Button>
            </form>

            <div
              {...dropzone.getRootProps()}
              className={cn("paper creation-card upload-card", dropzone.isDragActive && "drop-active")}
            >
              <span className="feature-icon"><Upload aria-hidden className="size-4" /></span>
              <h2>{fr.home.import}</h2>
              <p className="text-sm">{fr.home.drop}</p>
              <input {...dropzone.getInputProps()} />
              <Button busy={busy === "import"} onClick={dropzone.open}>
                {busy === "import" ? fr.home.importing : fr.home.choose}
              </Button>
              <p className="text-xs text-muted">{fr.home.formats}</p>
            </div>

            <div className="paper creation-card example-card">
              <span className="feature-icon"><FileCheck2 aria-hidden className="size-4" /></span>
              <h2>{fr.home.example}</h2>
              <p className="text-sm text-muted">{fr.home.exampleText}</p>
              <Button
                busy={busy === "example"}
                onClick={() =>
                  create("example", {
                    title: EXAMPLE_TITLE,
                    content: EXAMPLE_CONTENT,
                    format: "markdown",
                    template_id: "meeting_minutes",
                  })
                }
              >
                {fr.home.open}
              </Button>
            </div>
          </div>

          <section id="recent" aria-labelledby="recent-title" className="paper library-documents">
            <div className="library-list-header">
              <h2 id="recent-title">
                {fr.home.recent}
              </h2>
              <div className="library-search">
                <Search aria-hidden className="size-4" />
                <input
                  type="search"
                  className={fieldClass}
                  aria-label={fr.home.search}
                  placeholder={fr.home.search}
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                />
              </div>
              <select className={cn(fieldClass, "library-sort")} aria-label="Tri" value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="-updated_at">Modifié récemment</option>
                <option value="updated_at">Plus ancien</option>
                <option value="title">Titre</option>
              </select>
            </div>
            {documents.error ? <ErrorBanner error={documents.error} onRetry={() => void documents.refetch()} /> : null}
            {documents.isLoading && <Spinner label={fr.common.loading} />}
            {documents.data && !documents.data.items.length && <p className="library-empty">{fr.home.empty}</p>}
            <ul className="divide-y divide-border empty:hidden">
              {documents.data?.items.map((item) => (
                <li key={item.id} className="library-document">
                  <Link to={`/documents/${item.id}`} className="flex min-w-0 flex-1 items-center gap-2.5 font-medium hover:underline">
                    <span className="feature-icon feature-icon--small"><FileText aria-hidden className="size-4" /></span>
                    <span className="truncate">{item.title}</span>
                  </Link>
                  <span className="text-muted max-md:hidden">
                    {templates.data?.items.find((t) => t.id === item.template_id)?.name}
                  </span>
                  <HealthChip health={item.health} />
                  <span className="text-xs text-muted max-sm:hidden">{timeAgo(item.updated_at)}</span>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={fr.home.deleteAction(item.title)}
                    title={fr.common.delete}
                    onClick={() => setRemoving(item)}
                  >
                    <Trash2 aria-hidden className="size-4" />
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </main>
      <Dialog open={Boolean(removing)} onClose={() => setRemoving(null)} title={removing?.title ?? ""}>
        <p className="mb-4 text-sm">{fr.home.confirmDelete}</p>
        <div className="flex justify-end gap-2">
          <Button onClick={() => setRemoving(null)}>{fr.common.cancel}</Button>
          <Button variant="destructive" onClick={remove}>
            {fr.common.delete}
          </Button>
        </div>
      </Dialog>
    </AppFrame>
  );
}
