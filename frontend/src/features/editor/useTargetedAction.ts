import { useRef, useState } from "react";
import { api } from "../../lib/api";
import type { Selection } from "../../stores/ui";
import type { Suggestion } from "../../types/api";
import { useWorkspace } from "../workspace/context";

export type WritingAction = "correct" | "rephrase" | "simplify" | "plain_language" | "shorten" | "formal" | "explain" | "custom";

type Request = { action: WritingAction; selection: Selection; instruction?: string };
type Result = { suggestions: Suggestion[]; message: string | null };

export function useTargetedAction(open: () => void) {
  const { doc, flush, refresh } = useWorkspace();
  const inFlight = useRef(false);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<(Result & { request: Request }) | null>(null);
  const [failure, setFailure] = useState<{ request: Request; error: unknown } | null>(null);

  async function run(request: Request) {
    if (inFlight.current) return;
    inFlight.current = true;
    open();
    setPending(true);
    setFailure(null);
    setResult(null);
    try {
      if (!(await flush())) return;
      const output = await api.post<Result>(`/documents/${doc.id}/actions`, request);
      setResult({ ...output, request });
      refresh();
    } catch (error) {
      setFailure({ request, error });
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return { run, result, pending, failure };
}

export type TargetedAction = ReturnType<typeof useTargetedAction>;
