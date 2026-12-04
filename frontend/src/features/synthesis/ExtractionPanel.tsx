import { useState } from "react";
import { ErrorBanner } from "../../components/common";
import { Button } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api } from "../../lib/api";
import type { Extraction, Template } from "../../types/api";
import { useWorkspace } from "../workspace/context";

export function ExtractionPanel({ template }: { template?: Template }) {
  const workspace = useWorkspace();
  const [result, setResult] = useState<Extraction | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!template) return null;
  if (!template.checklist.length) return <p className="text-xs text-muted">{fr.synthesis.extractNoFields}</p>;
  const templateId = template.id;

  async function extract() {
    setBusy(true);
    setError(null);
    try {
      if (!(await workspace.flush())) return;
      setResult(await api.post<Extraction>(`/documents/${workspace.doc.id}/extractions`, { template_id: templateId }));
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "extraction.json";
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-2">
      <Button busy={busy} onClick={extract}>{fr.synthesis.extraction}</Button>
      {error ? <ErrorBanner error={error} onRetry={extract} /> : null}
      {result && (
        <>
          <dl className="space-y-2 break-words" aria-live="polite">
            {result.fields.map(({ path, status, value, source }) => (
              <div key={path}>
                <dt className="font-medium">{path}</dt>
                <dd>
                  {value === null
                    ? fr.synthesis.extractionStatus[status]
                    : typeof value === "boolean"
                      ? fr.synthesis.extractionBoolean[value ? "true" : "false"]
                      : value}
                  {source && (
                    <Button variant="link" onClick={() => workspace.goTo(source.block_id)}>
                      {fr.synthesis.source}
                    </Button>
                  )}
                </dd>
              </div>
            ))}
          </dl>
          <Button onClick={download}>{fr.synthesis.extractDownload}</Button>
        </>
      )}
    </div>
  );
}
