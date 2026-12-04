/** Annotations des suggestions et des marqueurs « à compléter ». */
import { Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { locate } from "../../lib/anchors";
import type { Anchor, Suggestion } from "../../types/api";
import { findBlock } from "./serialization";

export function anchorToRange(doc: PMNode, anchor: Anchor): { from: number; to: number } | null {
  const block = findBlock(doc, anchor.block_id);
  if (!block || !block.node.isTextblock) return null;
  const text = block.node.textContent;
  const start = block.pos + 1;
  if (anchor.scope === "block") return { from: start, to: start + text.length };
  const span = locate(text, anchor.quote, anchor.start);
  return span ? { from: start + span.start, to: start + span.end } : null;
}

interface Annotations {
  suggestions: Suggestion[];
  activeId: string | null;
}

const key = new PluginKey<Annotations & { set: DecorationSet }>("annotations");
const MARKER = /\[(À COMPLÉTER|À ARBITRER)[^\]]*\]/g;

function build(doc: PMNode, { suggestions, activeId }: Annotations): DecorationSet {
  const decorations: Decoration[] = [];
  for (const suggestion of suggestions) {
    const active = suggestion.id === activeId;
    for (const anchor of suggestion.anchors) {
      const block = findBlock(doc, anchor.block_id);
      if (!block) continue;
      let classes = `sg sg-${suggestion.family}${active ? " sg-active sg-pulse" : ""}`;
      const attributes = { "data-suggestion": suggestion.id };
      // Marqueur d'insertion et barre de marge portent sur le bloc entier.
      const wholeBlock = anchor.scope === "block" || suggestion.question?.insert.position === "after";
      if (wholeBlock) {
        if (suggestion.question?.insert.position === "after") classes += " sg-missing-insert";
        // Sans fond ni contour permanents : seule la sélection met le bloc en évidence.
        const blockClasses = classes.replace(" sg-missing ", " ");
        decorations.push(
          Decoration.node(block.pos, block.pos + block.node.nodeSize, { ...attributes, class: blockClasses }, attributes),
        );
        continue;
      }
      const range = anchorToRange(doc, anchor);
      if (range && range.to > range.from) {
        decorations.push(Decoration.inline(range.from, range.to, { ...attributes, class: classes }, attributes));
      }
    }
  }
  doc.descendants((node, pos) => {
    if (!node.isText || !node.text) return;
    for (const match of node.text.matchAll(MARKER)) {
      const from = pos + match.index;
      decorations.push(
        Decoration.inline(from, from + match[0].length, {
          class: match[1] === "À ARBITRER" ? "marker marker-arbitrate" : "marker",
        }),
      );
    }
  });
  return DecorationSet.create(doc, decorations);
}

export function setAnnotations(view: import("@tiptap/pm/view").EditorView, value: Annotations) {
  view.dispatch(view.state.tr.setMeta(key, value).setMeta("addToHistory", false));
}

export const AnnotationLayer = Extension.create<{ onSelect: (id: string) => void }>({
  name: "annotationLayer",
  addOptions: () => ({ onSelect: () => {} }),
  addProseMirrorPlugins() {
    const { onSelect } = this.options;
    return [
      new Plugin({
        key,
        state: {
          init: (_, state) => {
            const value: Annotations = { suggestions: [], activeId: null };
            return { ...value, set: build(state.doc, value) };
          },
          apply(tr, previous) {
            const next: Annotations | undefined = tr.getMeta(key);
            if (!next && !tr.docChanged) return previous;
            const value = next ?? { suggestions: previous.suggestions, activeId: previous.activeId };
            return { ...value, set: build(tr.doc, value) };
          },
        },
        props: {
          decorations: (state) => key.getState(state)?.set,
          handleClick(view, position) {
            const hit = key
              .getState(view.state)
              ?.set.find(position, position)
              .find((d) => d.spec["data-suggestion"]);
            if (hit) onSelect(hit.spec["data-suggestion"]);
            return false;
          },
        },
      }),
    ];
  },
});
