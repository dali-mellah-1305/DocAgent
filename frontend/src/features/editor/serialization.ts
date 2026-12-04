/** Conversion blocs canoniques ↔ JSON TipTap. */
import type { JSONContent } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import type { Block, BlockType } from "../../types/api";

const TO_NODE: Record<BlockType, string> = {
  paragraph: "paragraph",
  heading: "heading",
  list_item: "listItem",
  quote: "quote",
  code: "codeBlock",
  table: "tableBlock",
};
const TO_BLOCK = Object.fromEntries(Object.entries(TO_NODE).map(([block, node]) => [node, block as BlockType]));

export function blockToNode(block: Block): JSONContent {
  const attrs: Record<string, unknown> = { blockId: block.id, meta: block.meta ?? null };
  if (block.type === "heading") attrs.level = block.level ?? 1;
  if (block.type === "list_item") {
    attrs.level = block.level ?? 0;
    attrs.ordered = block.ordered ?? false;
  }
  if (block.type === "table") {
    attrs.rows = block.rows ?? [];
    return { type: TO_NODE.table, attrs };
  }
  return { type: TO_NODE[block.type], attrs, content: block.text ? [{ type: "text", text: block.text }] : [] };
}

export function blocksToDoc(blocks: Block[]): JSONContent {
  return { type: "doc", content: blocks.length ? blocks.map(blockToNode) : [{ type: "paragraph" }] };
}

export function nodeToBlock(node: PMNode): Block {
  const type = TO_BLOCK[node.type.name] ?? "paragraph";
  const block: Block = { id: node.attrs.blockId, type };
  if (node.attrs.meta) block.meta = node.attrs.meta;
  if (type === "table") {
    block.rows = node.attrs.rows;
    return block;
  }
  if (type === "heading" || type === "list_item") block.level = node.attrs.level;
  if (type === "list_item") block.ordered = node.attrs.ordered;
  block.text = node.textContent;
  return block;
}

export function docToBlocks(doc: PMNode): Block[] {
  const blocks: Block[] = [];
  doc.forEach((node) => blocks.push(nodeToBlock(node)));
  return blocks;
}

export function findBlock(doc: PMNode, blockId: string): { node: PMNode; pos: number } | null {
  let found: { node: PMNode; pos: number } | null = null;
  doc.forEach((node, pos) => {
    if (!found && node.attrs.blockId === blockId) found = { node, pos };
  });
  return found;
}
