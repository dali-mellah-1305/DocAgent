import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import { AppFrame, WorkspaceNav } from "../components/AppFrame";
import { ErrorBanner } from "../components/common";
import { Banner, Button, Spinner } from "../components/ui";
import { fr } from "../i18n/fr";
import { api, ApiError } from "../lib/api";
import { cn } from "../lib/format";
import type { Block, DocumentFull, VersionFull } from "../types/api";

const MARKER = /(\[(?:À COMPLÉTER|À ARBITRER)[^\]]*\])/;

function Content({ block }: { block: Block }) {
  if (block.type === "table") {
    return (
      <table>
        <tbody>
          {block.rows?.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  const parts = (block.text ?? "").split(MARKER).map((part, index) =>
    index % 2 ? (
      <span key={index} className={part.startsWith("[À ARBITRER") ? "marker marker-arbitrate" : "marker"}>
        {part}
      </span>
    ) : (
      part
    ),
  );
  if (block.type === "heading") {
    const Tag = (["h2", "h3", "h3"] as const)[(block.level ?? 1) - 1];
    return <Tag>{parts}</Tag>;
  }
  if (block.type === "list_item") {
    return (
      <p className="doc-li" data-level={block.level ?? 0}>
        {parts}
      </p>
    );
  }
  if (block.type === "quote") return <blockquote>{parts}</blockquote>;
  if (block.type === "code") return <pre>{parts}</pre>;
  return <p>{parts}</p>;
}

export function ProposalPage() {
  const { id = "", versionId = "" } = useParams();
  const navigate = useNavigate();
  return (
    <AppFrame stageClassName="workspace-layout">
      <WorkspaceNav className="library-rail" currentId={id} />
      <main className="proposal-workspace">
        <ProposalReview id={id} versionId={versionId} finish={() => navigate(`/documents/${id}`)} />
      </main>
    </AppFrame>
  );
}

export function ProposalReview({
  id,
  versionId,
  finish,
  beforeApply,
}: {
  id: string;
  versionId: string;
  finish: (action: "restore" | "discard") => Promise<void> | void;
  beforeApply?: () => Promise<boolean>;
}) {
  const client = useQueryClient();
  const [focused, setFocused] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const document_ = useQuery({
    queryKey: ["proposal-source", id],
    queryFn: () => api.get<DocumentFull>(`/documents/${id}`),
    gcTime: 0,
  });
  const version = useQuery({
    queryKey: ["version", versionId],
    queryFn: () => api.get<VersionFull>(`/documents/${id}/versions/${versionId}`),
  });

  const error = document_.error ?? version.error;
  if (error || !document_.data || !version.data?.proposal) {
    return <div className="p-4">
      {error ? <ErrorBanner error={error} /> : <Spinner label={fr.common.loading} />}
    </div>;
  }

  const proposal = version.data.proposal;
  const outdated = document_.data.revision !== version.data.revision_at_snapshot;
  const sources = new Set(focused ? (proposal.source_map[focused] ?? []) : []);
  const unplaced = new Set(proposal.coverage.unplaced_block_ids);

  async function decide(action: "restore" | "discard") {
    setBusy(action);
    try {
      if (action === "restore" && beforeApply && !(await beforeApply())) return;
      await api.post(`/documents/${id}/versions/${versionId}/${action}`);
      toast.success(action === "restore" ? fr.proposal.applied : fr.proposal.discarded);
      client.removeQueries({ queryKey: ["version", versionId] });
      await finish(action);
    } catch (failure) {
      toast.error((failure as ApiError).message);
      if (failure instanceof ApiError && failure.code === "REVISION_CONFLICT") void document_.refetch();
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
        <div className="stage-header">
          <div className="flex-1">
            {!beforeApply && <h1>{fr.proposal.title}</h1>}
            <p className="text-sm text-muted">
              {fr.proposal.coverage(proposal.coverage.covered, proposal.coverage.total)}
              {proposal.placeholders.length > 0 && ` · ${fr.proposal.toComplete(proposal.placeholders.length)}`}
            </p>
          </div>
          {!beforeApply && <Link className="text-sm text-primary underline" to={`/documents/${id}`}>
            {fr.proposal.back}
          </Link>}
          {proposal.status === "pending" && (
            <>
              <Button busy={busy === "discard"} onClick={() => decide("discard")}>
                {fr.proposal.discard}
              </Button>
              <Button variant="primary" busy={busy === "restore"} disabled={outdated} onClick={() => decide("restore")}>
                {fr.proposal.apply}
              </Button>
            </>
          )}
        </div>
        <div className="proposal-notes">
          {proposal.status !== "pending" && <Banner tone="info">{fr.proposal.closed}</Banner>}
          {proposal.status === "pending" && outdated && (
            <Banner tone="warning">{fr.proposal.outdated}</Banner>
          )}
          {proposal.unsourced_items.length > 0 && (
            <Banner tone="warning">
              {fr.proposal.unsourced} {proposal.unsourced_items.flatMap((u) => u.entities).join(", ")}
            </Banner>
          )}
          {proposal.notes.map((note) => (
            <p key={note} className="text-xs text-muted">
              {note}
            </p>
          ))}
        </div>
        <div className="proposal-columns">
          <section aria-labelledby="original" className="paper proposal-paper">
            <h2 id="original" className="proposal-label">
              {fr.proposal.original}
            </h2>
            <div className="doc">
              {document_.data.blocks.map((block) => (
                <div
                  key={block.id}
                  className={cn(
                    "rounded px-1",
                    sources.has(block.id) && "bg-primary-soft ring-2 ring-ring",
                    unplaced.has(block.id) && "border-l-4 border-warning",
                  )}
                >
                  <Content block={block} />
                  {unplaced.has(block.id) && <span className="text-xs text-warning">{fr.proposal.unplaced}</span>}
                </div>
              ))}
            </div>
          </section>
          <section aria-labelledby="proposed" className="paper proposal-paper">
            <h2 id="proposed" className="proposal-label">
              {fr.proposal.proposed}
            </h2>
            <p className="mb-3 text-xs text-muted">{fr.proposal.sources}</p>
            <div className="doc">
              {version.data.blocks.map((block) => (
                <div
                  key={block.id}
                  tabIndex={0}
                  className="rounded px-1 hover:bg-surface-2"
                  onFocus={() => setFocused(block.id)}
                  onMouseEnter={() => setFocused(block.id)}
                >
                  <Content block={block} />
                </div>
              ))}
            </div>
          </section>
        </div>
    </>
  );
}
