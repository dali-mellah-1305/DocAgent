/** Localisation d'extraits : exacte, puis normalisée (mêmes règles que le serveur). */

const MAP: Record<string, string> = {
  "’": "'",
  "‘": "'",
  "ʼ": "'",
  "“": '"',
  "”": '"',
  "–": "-",
  "—": "-",
};

function normalizeWithMap(text: string): { value: string; index: number[] } {
  let value = "";
  const index: number[] = [];
  let previousSpace = false;
  for (let i = 0; i < text.length; i++) {
    let char = MAP[text[i]] ?? text[i];
    if (/\s/.test(char)) {
      if (previousSpace) continue;
      char = " ";
      previousSpace = true;
    } else {
      previousSpace = false;
    }
    value += char;
    index.push(i);
  }
  return { value, index };
}

function occurrences(text: string, quote: string): [number, number][] {
  const found: [number, number][] = [];
  if (!quote) return found;
  for (let at = text.indexOf(quote); at >= 0; at = text.indexOf(quote, at + 1)) {
    found.push([at, at + quote.length]);
  }
  if (found.length) return found;
  const haystack = normalizeWithMap(text);
  const needle = normalizeWithMap(quote).value.trim();
  if (!needle) return found;
  for (let at = haystack.value.indexOf(needle); at >= 0; at = haystack.value.indexOf(needle, at + 1)) {
    found.push([haystack.index[at], haystack.index[at + needle.length - 1] + 1]);
  }
  return found;
}

/** Occurrence la plus proche de `hint`, ou null si l'extrait a disparu. */
export function locate(text: string, quote: string, hint = 0): { start: number; end: number } | null {
  const found = occurrences(text, quote);
  if (!found.length) return null;
  const [start, end] = found.reduce((best, span) =>
    Math.abs(span[0] - hint) < Math.abs(best[0] - hint) ? span : best,
  );
  return { start, end };
}
