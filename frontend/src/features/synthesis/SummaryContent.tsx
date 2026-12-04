import { Button } from "../../components/ui";
import { fr } from "../../i18n/fr";
import type { Summary } from "../../types/api";
import { useWorkspace } from "../workspace/context";

const SECTIONS = ["executive_summary", "key_points", "decisions", "actions", "open_questions", "caveats"] as const;

export function SummaryContent({ summary }: { summary: Summary }) {
  const { goTo } = useWorkspace();
  return (
    <div className="space-y-3">
      {SECTIONS.map((section) => {
        const items = summary[section];
        if (!items?.length) return null;
        return (
          <section key={section}>
            <h3 className="mb-1 font-semibold">{fr.synthesis.sections[section]}</h3>
            <ul className="list-disc space-y-1 pl-5">
              {items.map((item, index) => (
                <li key={index}>
                  {item.text}
                  {section === "actions" && (
                    <span className="text-muted">
                      {" — "}{fr.synthesis.owner} · {item.owner ?? fr.synthesis.unspecified} · {fr.synthesis.due} · {item.due ?? fr.synthesis.unspecified}
                    </span>
                  )}{" "}
                  {item.source_block_ids[0] && <Button variant="link" onClick={() => goTo(item.source_block_ids[0])}>{fr.synthesis.source}</Button>}
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
