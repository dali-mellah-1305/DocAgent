import { ArrowUp, Sparkles, X } from "lucide-react";
import { Tabs } from "radix-ui";
import { Boundary } from "../../components/common";
import { Button } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { type PanelTab, useUi } from "../../stores/ui";
import type { TargetedAction } from "../editor/useTargetedAction";
import { HealthTab } from "../health/HealthTab";
import { SuggestionPanel } from "../suggestions/SuggestionPanel";
import { SynthesisTab } from "../synthesis/SynthesisTab";
import { useSummary } from "../synthesis/useSummary";
import { AssistantResize } from "../workspace/AssistantResize";
import { type AssistantPrompt, AssistantTab } from "./AssistantTab";

const TABS: PanelTab[] = ["assistant", "health", "suggestions", "synthesis"];

export function WorkspaceAssistant({
  width,
  resize,
  visible,
  close,
  ask,
  prompt,
  targeted,
}: {
  width: number;
  resize: (width: number) => void;
  visible: boolean;
  close: () => void;
  ask: (text?: string) => void;
  prompt: AssistantPrompt | null;
  targeted: TargetedAction;
}) {
  const { tab, setTab } = useUi();
  const summary = useSummary();
  function summarize() {
    setTab("synthesis");
    if (!summary.generation.isPending) summary.generation.mutate();
  }

  return (
    <aside className="assistant-paper print:hidden" hidden={!visible} aria-label={fr.workspace.assistant}>
      <AssistantResize width={width} change={resize} />
      <Tabs.Root value={tab} onValueChange={(next) => setTab(next as PanelTab)} className="assistant-tabs">
        <div className="assistant-header">
          <h2><Sparkles aria-hidden className="size-4" /> {fr.workspace.assistant}</h2>
          <Button variant="ghost" size="icon" className="assistant-close" aria-label={fr.workspace.hideAssistant} onClick={close}>
            <X aria-hidden className="size-4" />
          </Button>
        </div>
        <Tabs.List aria-label={fr.workspace.openPanel} className="assistant-nav">
          {TABS.map((key) => <Tabs.Trigger key={key} value={key} className="assistant-tab">{fr.tabs[key]}</Tabs.Trigger>)}
        </Tabs.List>
        <Tabs.Content value="assistant" className="assistant-content" forceMount>
          <Boundary><AssistantTab targeted={targeted} prompt={prompt} ask={ask} summarize={summarize} /></Boundary>
        </Tabs.Content>
        <Tabs.Content value="health" className="assistant-content">
          <Boundary><HealthTab /></Boundary>
        </Tabs.Content>
        <Tabs.Content value="suggestions" className="assistant-content">
          <Boundary><SuggestionPanel /></Boundary>
        </Tabs.Content>
        <Tabs.Content value="synthesis" className="assistant-content" forceMount>
          <Boundary><SynthesisTab state={summary} /></Boundary>
        </Tabs.Content>
        {tab !== "assistant" && (
          <div className="assistant-dock">
            <button type="button" className="assistant-prompt" onClick={() => ask()}>
              <span>{fr.workspace.quickQuestion}</span>
              <span className="assistant-send"><ArrowUp aria-hidden className="size-4" /></span>
            </button>
          </div>
        )}
      </Tabs.Root>
    </aside>
  );
}
