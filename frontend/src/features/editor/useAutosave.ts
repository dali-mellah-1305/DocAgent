/** Sauvegarde 1,5 s après la dernière frappe, avec contrôle de révision et copie locale. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../../lib/api";
import type { Block } from "../../types/api";

export type SaveState = "saved" | "dirty" | "saving" | "offline" | "error" | "conflict";

export interface Draft {
  revision: number;
  blocks: Block[];
}

export const draftKey = (id: string) => `docagent.draft.${id}`;

export function readDraft(id: string): Draft | null {
  try {
    return JSON.parse(localStorage.getItem(draftKey(id)) ?? "null");
  } catch {
    return null;
  }
}

export function useAutosave(
  documentId: string,
  initialRevision: number,
  getBlocks: () => Block[] | null,
  onSaved: (result: { revision: number; updated_at: string }) => void,
) {
  const [status, setStatus] = useState<SaveState>("saved");
  const revision = useRef(initialRevision);
  const version = useRef(0); // nombre de modifications locales
  const savedVersion = useRef(0);
  const running = useRef<Promise<boolean> | null>(null);
  const timer = useRef<number>(undefined);
  const latest = useRef({ getBlocks, onSaved });
  latest.current = { getBlocks, onSaved };

  const save = useCallback(
    async (force = false): Promise<boolean> => {
      window.clearTimeout(timer.current);
      while (running.current) await running.current;
      if (!force && version.current === savedVersion.current) return true;
      const blocks = latest.current.getBlocks();
      if (!blocks) return false;
      const sent = version.current;
      setStatus("saving");
      running.current = (async () => {
        try {
          const result = await api.patch<{ revision: number; updated_at: string }>(`/documents/${documentId}`, {
            revision: revision.current,
            blocks,
            force,
          });
          revision.current = result.revision;
          savedVersion.current = sent;
          if (version.current === sent) {
            localStorage.removeItem(draftKey(documentId));
            setStatus("saved");
          } else {
            setStatus("dirty");
          }
          latest.current.onSaved(result);
          return true;
        } catch (error) {
          const api = error as ApiError;
          setStatus(api.code === "REVISION_CONFLICT" ? "conflict" : api.status === 0 ? "offline" : "error");
          return false;
        }
      })();
      const ok = await running.current;
      running.current = null;
      return ok;
    },
    [documentId],
  );

  const touch = useCallback(() => {
    version.current += 1;
    setStatus((current) => (current === "conflict" ? current : "dirty"));
    const blocks = latest.current.getBlocks();
    if (blocks) {
      try {
        localStorage.setItem(draftKey(documentId), JSON.stringify({ revision: revision.current, blocks }));
      } catch {
        // Stockage local plein : la sauvegarde serveur reste la référence.
      }
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void save(), 1500);
  }, [documentId, save]);

  /**
   * Le serveur a lui-même modifié le document (décision, restauration). Les frappes locales
   * non envoyées restent à enregistrer, sauf si `discard` (contenu remplacé).
   */
  const sync = useCallback(
    (next: number, discard = false) => {
      revision.current = next;
      if (!discard && version.current !== savedVersion.current) return;
      window.clearTimeout(timer.current);
      savedVersion.current = version.current;
      localStorage.removeItem(draftKey(documentId));
      setStatus("saved");
    },
    [documentId],
  );

  useEffect(() => {
    const retry = () => void save();
    const warn = (event: BeforeUnloadEvent) => {
      if (version.current !== savedVersion.current) event.preventDefault();
    };
    window.addEventListener("online", retry);
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("online", retry);
      window.removeEventListener("beforeunload", warn);
      void save(); // départ de la page
    };
  }, [save]);

  return { status, touch, sync, flush: save, overwrite: () => save(true) };
}
