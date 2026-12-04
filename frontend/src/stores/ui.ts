import { create } from "zustand";
import type { Family } from "../types/api";

export type PanelTab = "suggestions" | "health" | "synthesis" | "assistant";
export type Theme = "light" | "dark";

export interface Selection {
  block_id: string;
  start: number;
  end: number;
  quote: string;
}

const initialTheme = (): Theme => {
  const stored = localStorage.getItem("docagent.theme");
  if (stored === "light" || stored === "dark") return stored;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
};

interface UiState {
  theme: Theme;
  toggleTheme: () => void;
  tab: PanelTab;
  setTab: (tab: PanelTab) => void;
  panelOpen: boolean;
  setPanelOpen: (open: boolean) => void;
  activeId: string | null;
  setActive: (id: string | null) => void;
  family: Family | null;
  setFamily: (family: Family | null) => void;
  selection: Selection | null;
  setSelection: (selection: Selection | null) => void;
}

export const useUi = create<UiState>((set) => ({
  theme: initialTheme(),
  toggleTheme: () =>
    set((state) => {
      const theme = state.theme === "dark" ? "light" : "dark";
      localStorage.setItem("docagent.theme", theme);
      return { theme };
    }),
  tab: "assistant",
  setTab: (tab) => set({ tab }),
  panelOpen: false,
  setPanelOpen: (panelOpen) => set({ panelOpen }),
  activeId: null,
  setActive: (activeId) => set({ activeId }),
  family: null,
  setFamily: (family) => set({ family }),
  selection: null,
  setSelection: (selection) => set({ selection }),
}));
