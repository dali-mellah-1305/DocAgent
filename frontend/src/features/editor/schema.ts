/** Schéma plat : un nœud ProseMirror par bloc canonique (README §16.6). */
import { type Attributes, Extension, Node } from "@tiptap/core";
import { Plugin } from "@tiptap/pm/state";

export function newBlockId(): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  const bytes = crypto.getRandomValues(new Uint8Array(8));
  return "b_" + Array.from(bytes, (b) => alphabet[b % alphabet.length]).join("");
}

const common: Attributes = {
  blockId: { default: null, renderHTML: (a) => (a.blockId ? { "data-block-id": a.blockId } : {}), parseHTML: () => null },
  meta: { default: null, rendered: false },
};

const textblock = { group: "block", content: "text*", marks: "", whitespace: "pre" as const, defining: true };

export const Doc = Node.create({ name: "doc", topNode: true, content: "block+" });
export const Text = Node.create({ name: "text", group: "inline" });

export const Paragraph = Node.create({
  name: "paragraph",
  priority: 1000,
  ...textblock,
  defining: false,
  addAttributes: () => common,
  parseHTML: () => [{ tag: "p" }],
  renderHTML: ({ HTMLAttributes }) => ["p", HTMLAttributes, 0],
});

export const Heading = Node.create({
  name: "heading",
  ...textblock,
  addAttributes: () => ({ ...common, level: { default: 1, rendered: false } }),
  parseHTML: () => [1, 2, 3].map((level) => ({ tag: `h${level}`, attrs: { level } })),
  renderHTML: ({ node, HTMLAttributes }) => [`h${node.attrs.level}`, HTMLAttributes, 0],
});

// Pas de priorité élevée ici : le premier type du schéma est le bloc par défaut (Entrée),
// et ce doit rester le paragraphe.
export const ListItem = Node.create({
  name: "listItem",
  ...textblock,
  addAttributes: () => ({
    ...common,
    level: {
      default: 0,
      renderHTML: (a) => ({ "data-level": a.level }),
      parseHTML: (element) => Math.min(3, Number(element.getAttribute("data-level")) || 0),
    },
    ordered: {
      default: false,
      renderHTML: (a) => ({ "data-ordered": String(Boolean(a.ordered)) }),
      parseHTML: (element) => element.parentElement?.tagName === "OL",
    },
  }),
  parseHTML: () => [{ tag: "li" }, { tag: "p.doc-li", priority: 60 }], // avant la règle « p » (50)
  renderHTML: ({ HTMLAttributes }) => ["p", { ...HTMLAttributes, class: "doc-li" }, 0],
});

export const Quote = Node.create({
  name: "quote",
  ...textblock,
  addAttributes: () => common,
  parseHTML: () => [{ tag: "blockquote" }],
  renderHTML: ({ HTMLAttributes }) => ["blockquote", HTMLAttributes, 0],
});

export const Code = Node.create({
  name: "codeBlock",
  ...textblock,
  code: true,
  addAttributes: () => common,
  parseHTML: () => [{ tag: "pre", preserveWhitespace: "full" }],
  renderHTML: ({ HTMLAttributes }) => ["pre", HTMLAttributes, 0],
});

/** Tableau en lecture seule dans le MVP : conservé tel quel. */
export const Table = Node.create({
  name: "tableBlock",
  group: "block",
  atom: true,
  addAttributes: () => ({ ...common, rows: { default: [], rendered: false } }),
  renderHTML: ({ node, HTMLAttributes }) => [
    "table",
    HTMLAttributes,
    [
      "tbody",
      ...(node.attrs.rows as string[][]).map((row) => ["tr", ...row.map((cell) => ["td", cell] as const)] as const),
    ],
  ],
});

/** Chaque bloc porte un identifiant unique, y compris après une scission ou un collage. */
export const BlockId = Extension.create({
  name: "blockId",
  addProseMirrorPlugins: () => [
    new Plugin({
      appendTransaction(transactions, _previous, state) {
        if (!transactions.some((t) => t.docChanged)) return null;
        const seen = new Set<string>();
        const tr = state.tr;
        state.doc.forEach((node, position) => {
          const id = node.attrs.blockId as string | null;
          if (!id || seen.has(id)) {
            tr.setNodeMarkup(position, undefined, { ...node.attrs, blockId: newBlockId() });
          } else {
            seen.add(id);
          }
        });
        return tr.docChanged ? tr : null;
      },
    }),
  ],
});

export const BlockKeys = Extension.create({
  name: "blockKeys",
  priority: 1200,
  addKeyboardShortcuts() {
    return {
      "Shift-Enter": () => this.editor.commands.command(({ tr, dispatch }) => {
        dispatch?.(tr.insertText("\n"));
        return true;
      }),
      Enter: () => {
        const { $from, empty } = this.editor.state.selection;
        if ($from.parent.type.name === "codeBlock") return this.editor.commands.newlineInCode();
        if ($from.parent.type.name !== "listItem") return false;
        // Élément vide : on sort de la liste ; sinon un nouvel élément.
        if (empty && $from.parent.content.size === 0) return this.editor.commands.setNode("paragraph");
        return this.editor.commands.splitBlock();
      },
    };
  },
});

export const blockNodes = [Doc, Text, Paragraph, Heading, ListItem, Quote, Code, Table];
