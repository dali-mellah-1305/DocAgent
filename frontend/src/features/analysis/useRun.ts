import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { api } from "../../lib/api";
import type { Run } from "../../types/api";

export const isActive = (run: Run | undefined) => !run || run.status === "queued" || run.status === "running";

/** Interroge un traitement toutes les secondes jusqu'à sa fin, puis appelle onDone une fois. */
export function useRun(runId: string | null, onDone: (run: Run) => void) {
  const { data } = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.get<Run>(`/analyses/${runId}`),
    enabled: Boolean(runId),
    refetchInterval: (query) => (isActive(query.state.data) ? 1000 : false),
  });
  const handled = useRef<string | null>(null);
  useEffect(() => {
    if (data && data.id === runId && !isActive(data) && handled.current !== data.id) {
      handled.current = data.id;
      onDone(data);
    }
  }, [data, runId, onDone]);
  return { run: data, running: Boolean(runId) && isActive(data) };
}
