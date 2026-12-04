import { ChevronDown, Sparkles } from "lucide-react";
import { DropdownMenu } from "radix-ui";
import { useEffect, useRef, useState } from "react";
import { Button, Dialog, fieldClass, Spinner } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { type Selection, useUi } from "../../stores/ui";
import { useWorkspace } from "../workspace/context";
import type { TargetedAction } from "./useTargetedAction";

const ACTIONS = ["correct", "rephrase", "simplify"] as const;
const MORE_ACTIONS = ["explain", "shorten", "formal", "plain_language"] as const;

/** Sélection non vide à l'intérieur d'un seul bloc de texte. */
export function useEditorSelection() {
  const { editor } = useWorkspace();
  const setSelection = useUi((state) => state.setSelection);
  useEffect(() => {
    const update = () => {
      const { $from, $to, from, to, empty } = editor.state.selection;
      const block = $from.parent;
      const usable = !empty && $from.sameParent($to) && block.isTextblock && block.type.name !== "codeBlock";
      const quote = usable ? editor.state.doc.textBetween(from, to) : "";
      setSelection(
        quote.trim()
          ? { block_id: block.attrs.blockId, start: $from.parentOffset, end: $to.parentOffset, quote }
          : null,
      );
    };
    editor.on("selectionUpdate", update);
    return () => {
      editor.off("selectionUpdate", update);
      setSelection(null);
    };
  }, [editor, setSelection]);
}

export function SelectionToolbar({ targeted, ask }: { targeted: TargetedAction; ask: (prompt?: string) => void }) {
  const { selection } = useUi();
  const [custom, setCustom] = useState<Selection | null>(null);
  const [instruction, setInstruction] = useState("");
  const bar = useRef<HTMLDivElement>(null);
  const { editor } = useWorkspace();

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === ".") {
        event.preventDefault();
        bar.current?.querySelector("button")?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Au-dessus de la sélection (bord inférieur ancré, quelle que soit la hauteur de la barre),
  // ou en dessous s'il manque de place : la sélection n'est jamais masquée.
  let position: React.CSSProperties | null = null;
  if (selection && !editor.isDestroyed) {
    const start = editor.view.coordsAtPos(editor.state.selection.from);
    const end = editor.view.coordsAtPos(editor.state.selection.to);
    const width = Math.min(560, window.innerWidth - 16);
    const above = start.top > 200;
    position = {
      top: above ? start.top - 8 : end.bottom + 8,
      left: Math.max(8, Math.min(start.left - 40, window.innerWidth - width - 8)),
      transform: above ? "translateY(-100%)" : undefined,
    };
  }

  return (
    <>
      {selection && position && (
        <div
          ref={bar}
          role="toolbar"
          aria-label={fr.selection.label}
          className="fixed z-30 flex max-w-[min(35rem,calc(100vw-1rem))] flex-wrap gap-0.5 rounded-lg border border-border bg-background p-1 shadow-lg max-md:!top-auto max-md:!bottom-16 max-md:!left-2 max-md:!transform-none"
          style={position}
          // Conserver la sélection dans l'éditeur pendant le clic.
          onMouseDown={(event) => event.preventDefault()}
          onKeyDown={(event) => event.key === "Escape" && editor.commands.focus()}
        >
          {targeted.pending ? (
            <Spinner label={fr.selection.running} />
          ) : (
            <>
              {ACTIONS.map((action) => (
                <Button key={action} size="sm" variant="ghost" onClick={() => targeted.run({ action, selection })}>
                  {fr.selection[action]}
                </Button>
              ))}
              <Button size="sm" variant="ghost" onClick={() => ask()}>
                <Sparkles aria-hidden className="size-3.5" /> {fr.selection.ask}
              </Button>
              <DropdownMenu.Root modal={false}>
                <DropdownMenu.Trigger asChild>
                  <Button size="sm" variant="ghost" aria-label={fr.selection.more}>
                    <ChevronDown aria-hidden className="size-4" />
                  </Button>
                </DropdownMenu.Trigger>
                <DropdownMenu.Portal>
                  <DropdownMenu.Content className="editor-action-menu" sideOffset={5} align="end">
                    {MORE_ACTIONS.map((action) => (
                      <DropdownMenu.Item key={action} onSelect={() => targeted.run({ action, selection })}>
                        {fr.selection[action]}
                      </DropdownMenu.Item>
                    ))}
                    <DropdownMenu.Item onSelect={() => ask(fr.selection.summaryPrompt)}>{fr.selection.summarize}</DropdownMenu.Item>
                    <DropdownMenu.Item onSelect={() => ask(fr.selection.coherencePrompt)}>{fr.selection.coherence}</DropdownMenu.Item>
                    <DropdownMenu.Item onSelect={() => setCustom(selection)}>{fr.selection.custom}</DropdownMenu.Item>
                  </DropdownMenu.Content>
                </DropdownMenu.Portal>
              </DropdownMenu.Root>
            </>
          )}
        </div>
      )}
      <Dialog open={Boolean(custom)} onClose={() => setCustom(null)} title={fr.selection.customLabel}>
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!custom || !instruction.trim()) return;
            void targeted.run({ action: "custom", selection: custom, instruction: instruction.trim() });
            setCustom(null);
            setInstruction("");
          }}
        >
          <p className="text-sm text-muted">« {custom?.quote} »</p>
          <input
            autoFocus
            aria-label={fr.selection.customLabel}
            className={fieldClass}
            maxLength={500}
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
          />
          <Button type="submit" variant="primary" disabled={!instruction.trim()}>
            {fr.suggestions.apply}
          </Button>
        </form>
      </Dialog>
    </>
  );
}
