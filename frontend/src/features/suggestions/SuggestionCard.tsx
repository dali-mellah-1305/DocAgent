import { CircleHelp, Info, ListTree, OctagonAlert, PenLine, ShieldCheck, SpellCheck, TriangleAlert } from "lucide-react";
import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, fieldClass } from "../../components/ui";
import { fr } from "../../i18n/fr";
import { api, ApiError } from "../../lib/api";
import { cn } from "../../lib/format";
import { useUi } from "../../stores/ui";
import type { Family, Mutation, Suggestion } from "../../types/api";
import { useWorkspace } from "../workspace/context";
import { DiffInline } from "./DiffInline";

const FAMILY_ICON: Record<Family, typeof SpellCheck> = {
  corrections: SpellCheck,
  clarity: PenLine,
  coherence: TriangleAlert,
  missing: CircleHelp,
  structure: ListTree,
};
const SEVERITY_ICON = { info: Info, warning: TriangleAlert, critical: OctagonAlert };

export function SuggestionCard({
  suggestion,
  comparison = false,
  onDecision,
}: {
  suggestion: Suggestion;
  comparison?: boolean;
  onDecision?: (status: string) => void;
}) {
  const workspace = useWorkspace();
  const { activeId, setActive } = useUi();
  const [busy, setBusy] = useState<string | null>(null);
  const [choice, setChoice] = useState("");
  const [custom, setCustom] = useState("");
  const [answer, setAnswer] = useState("");
  const [variant, setVariant] = useState(0);
  const ref = useRef<HTMLLIElement>(null);
  const id = useId();
  const active = activeId === suggestion.id;
  const Icon = FAMILY_ICON[suggestion.family];
  const SeverityIcon = SEVERITY_ICON[suggestion.severity];
  const anchor = suggestion.anchors[0];

  useEffect(() => {
    if (active) ref.current?.scrollIntoView({ block: "nearest" });
  }, [active]);

  async function decide(name: string, path: string, body: unknown) {
    setBusy(name);
    try {
      const result = await workspace.mutate(() => api.post<Mutation>(`/suggestions/${suggestion.id}/${path}`, body));
      if (result) {
        if (path === "accept") toast.success(fr.suggestions.accepted);
        onDecision?.(result.suggestion?.status ?? (path === "reject" ? "rejected" : "accepted"));
      }
    } catch (error) {
      const failure = error as ApiError;
      toast.error(failure.code === "SUGGESTION_STALE" ? fr.suggestions.stale : failure.message);
      workspace.refresh();
    } finally {
      setBusy(null);
    }
  }

  const show = () => {
    setActive(suggestion.id);
    workspace.goTo(anchor.block_id, anchor.scope === "block" ? undefined : anchor.quote);
  };
  const directlyAcceptable = suggestion.kind === "replace" || suggestion.kind === "delete";
  const accept = () => decide("accept", "accept", variant ? { alternative_index: variant } : {});
  const reject = () => decide("reject", "reject", {});

  function onKeyDown(event: KeyboardEvent) {
    // Raccourcis à une touche : uniquement quand la carte elle-même a le focus (WCAG 2.1.4).
    if (event.target !== event.currentTarget || event.ctrlKey || event.metaKey || event.altKey) return;
    if (event.key === "Enter") show();
    else if (event.key.toLowerCase() === "r") void reject();
    else if (event.key.toLowerCase() === "a" && directlyAcceptable) void accept();
    else return;
    event.preventDefault();
  }

  const alternatives = directlyAcceptable ? [suggestion.replacement ?? "", ...suggestion.alternatives] : [];

  return (
    <li
      ref={ref}
      tabIndex={0}
      onKeyDown={onKeyDown}
      onFocus={(event) => event.target === event.currentTarget && setActive(suggestion.id)}
      data-testid="suggestion-card"
      data-kind={suggestion.kind}
      data-family={suggestion.family}
      data-comparison={comparison || undefined}
      aria-labelledby={`${id}-title`}
      className={cn(
        "suggestion-card space-y-2 p-3 text-sm",
        active && "ring-2 ring-ring",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 id={`${id}-title`} className="suggestion-category">
          <Icon aria-hidden className="size-4" />
          {fr.categories[suggestion.category] ?? suggestion.category}
        </h3>
        <Badge>
          <SeverityIcon aria-hidden className="size-3.5" />
          {fr.severity[suggestion.severity]}
        </Badge>
      </div>

      {suggestion.title && <p className="font-semibold">{suggestion.title}</p>}

      {directlyAcceptable && (comparison ? (
        <div className="review-comparison">
          <div className="review-original"><strong>{fr.suggestions.original}</strong><p>{suggestion.original}</p></div>
          <div className="review-improved"><strong>{fr.suggestions.improved}</strong><p>{alternatives[variant] || fr.suggestions.removedPassage}</p></div>
          <details>
            <summary>{fr.suggestions.diff}</summary>
            <DiffInline before={suggestion.original ?? ""} after={alternatives[variant] ?? ""} />
          </details>
        </div>
      ) : <DiffInline before={suggestion.original ?? ""} after={alternatives[variant] ?? ""} />)}
      {alternatives.length > 1 && (
        <div className="flex flex-wrap gap-1">
          {alternatives.map((_, index) => (
            <Button
              key={index}
              size="sm"
              variant={variant === index ? "primary" : "secondary"}
              aria-pressed={variant === index}
              onClick={() => setVariant(index)}
            >
              {fr.suggestions.alternative(index + 1)}
            </Button>
          ))}
        </div>
      )}

      {(suggestion.kind === "resolve_choice" || suggestion.kind === "comment") && (
        <ul className="space-y-1">
          {suggestion.anchors.map((evidence, index) => (
            <li key={index} className="flex items-start justify-between gap-2">
              <span className="min-w-0 break-words">« {evidence.quote} »</span>
              <Button variant="link" onClick={() => workspace.goTo(evidence.block_id, evidence.quote)}>
                {fr.suggestions.show}
              </Button>
            </li>
          ))}
        </ul>
      )}

      <p className="text-muted">{suggestion.explanation}</p>

      {suggestion.kind === "resolve_choice" && (
        <fieldset className="space-y-1">
          <legend className="sr-only">{suggestion.title}</legend>
          {suggestion.options.map((option) => (
            <label key={option.option_id} className="flex min-h-6 items-center gap-2">
              <input
                type="radio"
                name={id}
                value={option.option_id}
                checked={choice === option.option_id}
                onChange={() => setChoice(option.option_id)}
              />
              {option.label}
            </label>
          ))}
          {suggestion.allow_custom && (
            <label className="flex items-center gap-2">
              <input type="radio" name={id} checked={choice === "custom"} onChange={() => setChoice("custom")} />
              <span className="shrink-0">{fr.suggestions.other}</span>
              <input
                aria-label={fr.suggestions.other}
                className={cn(fieldClass, "py-1")}
                value={custom}
                maxLength={500}
                onFocus={() => setChoice("custom")}
                onChange={(event) => setCustom(event.target.value)}
              />
            </label>
          )}
        </fieldset>
      )}

      {suggestion.kind === "question" && suggestion.question && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (answer.trim()) void decide("accept", "answer", { answer: answer.trim() });
          }}
        >
          <label htmlFor={`${id}-answer`} className="block font-medium">
            {suggestion.question.text}
          </label>
          <input
            id={`${id}-answer`}
            className={fieldClass}
            value={answer}
            maxLength={500}
            placeholder={fr.suggestions.answer}
            onChange={(event) => setAnswer(event.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" size="sm" variant="primary" busy={busy === "accept"} disabled={!answer.trim()}>
              {fr.suggestions.insert}
            </Button>
            <Button size="sm" busy={busy === "leave"} onClick={() => decide("leave", "answer", { leave_placeholder: true })}>
              {fr.suggestions.leave}
            </Button>
          </div>
        </form>
      )}

      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
        <span title={fr.suggestions.confidenceHint}>
          {fr.suggestions.confidence} {fr.confidence[suggestion.confidence]}
        </span>
        <span>{fr.agents[suggestion.agent] ?? suggestion.agent}</span>
        {suggestion.verification.status === "passed" ? (
          <span className="inline-flex items-center gap-1">
            <ShieldCheck aria-hidden className="size-3.5" />
            {fr.suggestions.verified}
          </span>
        ) : (
          <span className="inline-flex items-center gap-1 text-warning">
            <TriangleAlert aria-hidden className="size-3.5" />
            {fr.suggestions.review}
          </span>
        )}
      </p>

      <div className="flex flex-wrap gap-2">
        {directlyAcceptable && (
          <Button size="sm" variant="primary" busy={busy === "accept"} onClick={accept}>
            {fr.suggestions.accept}
          </Button>
        )}
        {suggestion.kind === "resolve_choice" && (
          <Button
            size="sm"
            variant="primary"
            busy={busy === "accept"}
            disabled={!choice || (choice === "custom" && !custom.trim())}
            onClick={() =>
              decide("accept", "accept", choice === "custom" ? { custom_value: custom.trim() } : { option_id: choice })
            }
          >
            {fr.suggestions.apply}
          </Button>
        )}
        <Button size="sm" busy={busy === "reject"} onClick={reject}>
          {directlyAcceptable ? fr.suggestions.reject : fr.suggestions.ignore}
        </Button>
        <Button size="sm" variant="ghost" onClick={show}>
          {fr.suggestions.show}
        </Button>
      </div>
    </li>
  );
}
