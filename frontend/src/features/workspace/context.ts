import type { Editor } from "@tiptap/core";
import { createContext, useContext } from "react";
import type { DocumentFull, Mutation, Suggestion } from "../../types/api";

export interface Workspace {
  doc: DocumentFull;
  editor: Editor;
  suggestions: Suggestion[];
  suggestionsError: unknown;
  /** Enregistre les modifications en attente. Obligatoire avant toute action IA ou décision. */
  flush: () => Promise<boolean>;
  /** Enregistre, verrouille l'éditeur, exécute la décision puis applique les blocs renvoyés. */
  mutate: (request: () => Promise<Mutation>) => Promise<Mutation | null>;
  /** Recharge le document depuis le serveur (restauration, conflit). */
  reload: () => Promise<void>;
  refresh: () => void;
  goTo: (blockId: string, quote?: string) => void;
  analyze: () => void;
  analyzeFamily: (family: "coherence" | "corrections") => void;
  analyzing: boolean;
  openProposal: (versionId: string) => void;
}

export const WorkspaceContext = createContext<Workspace | null>(null);

export function useWorkspace(): Workspace {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("hors de l'espace de travail");
  return value;
}
