import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Banner, Button, Dialog, fieldClass } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, ApiError } from "../../lib/api";
import type { Page, Version } from "../../types/api";
import { docToBlocks } from "../editor/serialization";
import { useWorkspace } from "../workspace/context";

type Format = keyof typeof fr.export.formats;
const MARKER = /\[(?:À COMPLÉTER|À ARBITRER)[^\]]*\]/g;

export function ExportDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const workspace = useWorkspace();
  const { doc } = workspace;
  const [format, setFormat] = useState<Format>("docx");
  const [versionId, setVersionId] = useState("");
  const [include, setInclude] = useState({ summary: false, change_log: false, metadata: false });
  const [busy, setBusy] = useState(false);
  const versions = useQuery({
    queryKey: ["versions", doc.id],
    queryFn: () => api.get<Page<Version>>(`/documents/${doc.id}/versions`),
    enabled: open,
  });

  const markers = open
    ? docToBlocks(workspace.editor.state.doc).reduce((n, b) => n + (b.text?.match(MARKER)?.length ?? 0), 0)
    : 0;

  async function submit() {
    setBusy(true);
    try {
      if (!(await workspace.flush())) return;
      if (format === "pdf") {
        onClose();
        window.setTimeout(() => window.print(), 200);
        return;
      }
      await api.download(`/documents/${doc.id}/exports`, { format, version_id: versionId || undefined, include });
      onClose();
    } catch (error) {
      toast.error((error as ApiError).message);
    } finally {
      setBusy(false);
    }
  }

  const options: [keyof typeof include, string][] = [
    ["summary", fr.export.summary],
    ["change_log", fr.export.changeLog],
    ["metadata", fr.export.metadata],
  ];

  return (
    <Dialog open={open} onClose={onClose} title={fr.export.title}>
      <div className="space-y-3 text-sm">
        <label className="block">
          <span className="mb-1 block font-medium">{fr.export.version}</span>
          <select className={fieldClass} value={versionId} onChange={(event) => setVersionId(event.target.value)}>
            <option value="">{fr.export.current(doc.revision)}</option>
            {versions.data?.items.map((version) => (
              <option key={version.id} value={version.id}>
                v{version.number} · {version.label ?? fr.versions.reasons[version.reason] ?? version.reason}
              </option>
            ))}
          </select>
        </label>
        <fieldset>
          <legend className="mb-1 font-medium">{fr.export.format}</legend>
          {(Object.keys(fr.export.formats) as Format[]).map((key) => (
            <label key={key} className="flex min-h-6 items-center gap-2">
              <input type="radio" name="format" checked={format === key} onChange={() => setFormat(key)} />
              {fr.export.formats[key]}
            </label>
          ))}
        </fieldset>
        <fieldset disabled={format === "pdf"} className="disabled:opacity-50">
          <legend className="mb-1 font-medium">{fr.export.include}</legend>
          {options.map(([key, label]) => (
            <label key={key} className="flex min-h-6 items-center gap-2">
              <input
                type="checkbox"
                checked={include[key]}
                onChange={(event) => setInclude({ ...include, [key]: event.target.checked })}
              />
              {label}
            </label>
          ))}
        </fieldset>
        {markers > 0 && <Banner tone="warning">{fr.export.markers(markers)}</Banner>}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{fr.common.cancel}</Button>
          <Button variant="primary" busy={busy} onClick={submit}>
            {fr.export.submit}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
