import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../lib/api";
import type { Summary } from "../../types/api";
import { useWorkspace } from "../workspace/context";

export function useSummary() {
  const { doc, flush } = useWorkspace();
  const client = useQueryClient();
  const key = ["summary", doc.id];
  const path = `/documents/${doc.id}/summaries`;
  const query = useQuery({ queryKey: key, queryFn: () => api.get<{ summary: Summary | null }>(path) });
  const generation = useMutation({
    mutationFn: async () => {
      if (!(await flush())) return null;
      return api.post<{ summary: Summary; dropped_items: number }>(path);
    },
    onSuccess: (result) => {
      if (result) client.setQueryData(key, { summary: result.summary });
    },
  });
  return { query, generation };
}

export type SummaryState = ReturnType<typeof useSummary>;
