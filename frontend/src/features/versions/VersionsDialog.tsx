import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ErrorBanner } from "../../components/common";
import { Badge, Button, Dialog, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, ApiError } from "../../lib/api";
import { dateTime } from "../../lib/format";
import type { Block, Page, Version, VersionFull } from "../../types/api";
import { docToBlocks } from "../editor/serialization";
import { DiffInline } from "../suggestions/DiffInline";
import { useWorkspace } from "../workspace/context";

const asText = (blocks: Block[]) =>
  blocks.map((b) => (b.type === "table" ? (b.rows ?? []).map((r) => r.join(" | ")).join("\n") : b.text)).join("\n\n");

export async function saveVersion(documentId: string, flush: () => Promise<boolean>) {
  try {
    if (!(await flush())) return false;
    await api.post(`/documents/${documentId}/versions`);
    toast.success(fr.versions.saved);
    return true;
  } catch (error) {
    toast.error((error as ApiError).message);
    return false;
  }
}

export function VersionsDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const workspace = useWorkspace();
  const client = useQueryClient();
  const { doc } = workspace;
  const [compared, setCompared] = useState<VersionFull | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const key = ["versions", doc.id];
  const { data, error, refetch } = useQuery({
    queryKey: key,
    queryFn: () => api.get<Page<Version>>(`/documents/${doc.id}/versions`),
    enabled: open,
    refetchOnMount: "always",
  });

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } catch (failure) {
      toast.error((failure as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const restore = (versionId: string) =>
    run(async () => {
      if (!(await workspace.flush())) return;
      await api.post(`/documents/${doc.id}/versions/${versionId}/restore`);
      await workspace.reload();
      await client.invalidateQueries({ queryKey: key });
      setConfirming(null);
      toast.success(fr.versions.restored);
    });

  const compare = (versionId: string) =>
    run(async () => setCompared(await api.get<VersionFull>(`/documents/${doc.id}/versions/${versionId}`)));

  return (
    <Dialog open={open} onClose={onClose} title={fr.versions.title} wide>
      <Button
        className="mb-3"
        busy={busy}
        onClick={() =>
          run(async () => {
            await saveVersion(doc.id, workspace.flush);
            await client.invalidateQueries({ queryKey: key });
          })
        }
      >
        {fr.versions.save}
      </Button>
      {error ? <ErrorBanner error={error} onRetry={() => void refetch()} /> : null}
      {!data && !error && <Spinner label={fr.common.loading} />}
      <ol className="divide-y divide-border text-sm">
        {data?.items.map((version) => (
          <li key={version.id} className="flex flex-wrap items-center gap-2 py-2">
            <span className="font-mono font-medium">v{version.number}</span>
            <span className="flex-1">
              {version.label ?? fr.versions.reasons[version.reason] ?? version.reason}
              <span className="block text-xs text-muted">{dateTime(version.created_at)}</span>
            </span>
            {version.proposal_status && <Badge>{fr.versions.proposalStatus[version.proposal_status]}</Badge>}
            {version.proposal_status === "pending" ? (
              <Button size="sm" onClick={() => { onClose(); workspace.openProposal(version.id); }}>
                {fr.versions.review}
              </Button>
            ) : (
              <>
                <Button size="sm" variant="ghost" onClick={() => compare(version.id)}>
                  {fr.versions.compare}
                </Button>
                {version.kind === "snapshot" &&
                  (confirming === version.id ? (
                    <span className="flex w-full flex-wrap items-center justify-end gap-2">
                      <span className="text-xs">{fr.versions.confirm}</span>
                      <Button size="sm" variant="primary" busy={busy} onClick={() => restore(version.id)}>
                        {fr.versions.restore}
                      </Button>
                      <Button size="sm" onClick={() => setConfirming(null)}>
                        {fr.common.cancel}
                      </Button>
                    </span>
                  ) : (
                    <Button size="sm" onClick={() => setConfirming(version.id)}>
                      {fr.versions.restore}
                    </Button>
                  ))}
              </>
            )}
          </li>
        ))}
      </ol>
      {compared && (
        <section className="mt-4 rounded-lg border border-border p-3">
          <h3 className="mb-2 text-sm font-semibold">{fr.versions.comparing(compared.number)}</h3>
          <DiffInline before={asText(compared.blocks)} after={asText(docToBlocks(workspace.editor.state.doc))} />
        </section>
      )}
    </Dialog>
  );
}
