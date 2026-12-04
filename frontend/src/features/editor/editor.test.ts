import { getSchema } from "@tiptap/core";
import { describe, expect, it } from "vitest";
import { locate } from "../../lib/anchors";
import { wordDiff } from "../../lib/diff";
import type { Block } from "../../types/api";
import { anchorToRange } from "./decorations";
import { blockNodes } from "./schema";
import { blocksToDoc, docToBlocks } from "./serialization";

const schema = getSchema(blockNodes);

const blocks: Block[] = [
  { id: "b_01", type: "heading", level: 2, text: "Titre" },
  { id: "b_02", type: "paragraph", text: "L’équipe  projet\nvalide le budget.", meta: { page: 1 } },
  { id: "b_03", type: "list_item", level: 1, ordered: true, text: "Karim : développer" },
  { id: "b_04", type: "quote", text: "Citation" },
  { id: "b_05", type: "code", text: "a = 1\nb = 2" },
  { id: "b_06", type: "table", rows: [["a", "b"]] },
  { id: "b_07", type: "paragraph", text: "" },
];

describe("sérialisation", () => {
  it("fait un aller-retour sans perte", () => {
    const doc = schema.nodeFromJSON(blocksToDoc(blocks));
    doc.check();
    expect(docToBlocks(doc)).toEqual(blocks);
  });

  it("crée un paragraphe par défaut (touche Entrée), jamais un élément de liste", () => {
    expect(schema.topNodeType.contentMatch.defaultType?.name).toBe("paragraph");
  });

  it("produit un paragraphe vide pour un document vide", () => {
    expect(blocksToDoc([]).content).toHaveLength(1);
  });
});

describe("ancrage", () => {
  const doc = schema.nodeFromJSON(blocksToDoc(blocks));

  it("convertit une ancre en positions ProseMirror, apostrophes et espaces normalisés", () => {
    const range = anchorToRange(doc, { block_id: "b_02", start: 0, end: 15, quote: "L'équipe projet" })!;
    expect(doc.textBetween(range.from, range.to)).toBe("L’équipe  projet");
  });

  it("renvoie null quand l'extrait a disparu", () => {
    expect(anchorToRange(doc, { block_id: "b_02", start: 0, end: 3, quote: "absent" })).toBeNull();
    expect(anchorToRange(doc, { block_id: "b_zz", start: 0, end: 3, quote: "Titre" })).toBeNull();
  });

  it("retient l'occurrence la plus proche de la position mémorisée", () => {
    expect(locate("abc abc", "abc", 5)).toEqual({ start: 4, end: 7 });
  });
});

describe("diff", () => {
  it("isole le mot modifié", () => {
    const parts = wordDiff("Les participant ont", "Les participants ont");
    expect(parts.filter((p) => p.type === "removed").map((p) => p.value)).toEqual(["participant"]);
    expect(parts.filter((p) => p.type === "added").map((p) => p.value)).toEqual(["participants"]);
  });
});
