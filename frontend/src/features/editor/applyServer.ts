/** Applique les blocs renvoyés par le serveur en une transaction (annulable par Ctrl+Z). */
import type { Editor } from "@tiptap/core";
import type { Mutation } from "../../types/api";
import { blockToNode, findBlock } from "./serialization";

export function applyServer(editor: Editor, change: Mutation["document"]) {
  const { state, view } = editor;
  const tr = state.tr;

  for (const block of change.changed_blocks) {
    const found = findBlock(tr.doc, block.id);
    if (!found) continue;
    const next = state.schema.nodeFromJSON(blockToNode(block));
    tr.replaceWith(found.pos, found.pos + found.node.nodeSize, next);
  }
  for (const { after_block_id, block } of change.inserted_blocks) {
    if (findBlock(tr.doc, block.id)) continue;
    const previous = after_block_id ? findBlock(tr.doc, after_block_id) : null;
    const position = previous ? previous.pos + previous.node.nodeSize : after_block_id ? tr.doc.content.size : 0;
    tr.insert(position, state.schema.nodeFromJSON(blockToNode(block)));
  }
  for (const id of change.deleted_block_ids) {
    const found = findBlock(tr.doc, id);
    if (found) tr.delete(found.pos, found.pos + found.node.nodeSize);
  }
  if (tr.docChanged) view.dispatch(tr.setMeta("server", true));
}
