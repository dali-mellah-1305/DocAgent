import { fr } from "../../i18n/fr";
import { wordDiff } from "../../lib/diff";

/** Diff mot à mot ; suppressions et ajouts sont aussi annoncés aux lecteurs d'écran. */
export function DiffInline({ before, after }: { before: string; after: string }) {
  return (
    <p className="text-[15px] leading-6 whitespace-pre-wrap">
      {wordDiff(before, after).map((part, index) => {
        if (part.type === "same") return <span key={index}>{part.value}</span>;
        const removed = part.type === "removed";
        const Tag = removed ? "del" : "ins";
        return (
          <Tag key={index} className={removed ? "bg-del-bg text-del" : "bg-ins-bg text-ins"}>
            <span className="sr-only">{removed ? fr.suggestions.removed : fr.suggestions.added} </span>
            {part.value}
          </Tag>
        );
      })}
    </p>
  );
}
