import { Placeholder, UndoRedo } from "@tiptap/extensions";
import { useEditor } from "@tiptap/react";
import { useRef } from "react";
import { fr } from "../../i18n/fr";
import type { Block } from "../../types/api";
import { AnnotationLayer } from "./decorations";
import { BlockId, BlockKeys, blockNodes } from "./schema";
import { blocksToDoc } from "./serialization";

export function useDocEditor(
  blocks: Block[],
  language: string,
  onChange: () => void,
  onSelectSuggestion: (id: string) => void,
) {
  const callbacks = useRef({ onChange, onSelectSuggestion });
  callbacks.current = { onChange, onSelectSuggestion };

  return useEditor({
    extensions: [
      ...blockNodes,
      BlockId,
      BlockKeys,
      UndoRedo,
      Placeholder.configure({ placeholder: fr.workspace.placeholder }),
      AnnotationLayer.configure({ onSelect: (id) => callbacks.current.onSelectSuggestion(id) }),
    ],
    content: blocksToDoc(blocks),
    editorProps: {
      attributes: {
        class: "doc",
        lang: language,
        role: "textbox",
        "aria-multiline": "true",
        "aria-label": fr.workspace.editorLabel,
      },
    },
    onUpdate: ({ transaction }) => {
      // Les blocs appliqués par le serveur sont déjà enregistrés.
      if (!transaction.getMeta("server")) callbacks.current.onChange();
    },
  });
}
