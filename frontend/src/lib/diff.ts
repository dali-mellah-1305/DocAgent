import { diffWordsWithSpace } from "diff";

export interface DiffPart {
  type: "same" | "removed" | "added";
  value: string;
}

export function wordDiff(before: string, after: string): DiffPart[] {
  return diffWordsWithSpace(before, after).map((part) => ({
    type: part.added ? "added" : part.removed ? "removed" : "same",
    value: part.value,
  }));
}
