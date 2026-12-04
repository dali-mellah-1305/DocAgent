/** Composants de base, dans l'esprit shadcn/ui (Radix), possédés par le dépôt. */
import { Loader2, X } from "lucide-react";
import { Dialog as Radix } from "radix-ui";
import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";
import { fr } from "../i18n/fr";
import { cn } from "../lib/format";

const VARIANTS = {
  primary: "bg-primary text-primary-foreground hover:bg-primary-hover",
  secondary: "border border-input-border bg-background hover:bg-surface-2",
  ghost: "hover:bg-surface-2",
  destructive: "bg-danger text-white hover:opacity-90 dark:text-background",
  link: "text-primary underline-offset-2 hover:underline",
};
const SIZES = { sm: "h-8 px-2.5 text-sm", md: "h-9 px-3 text-sm", lg: "h-11 px-4 text-base", icon: "h-9 w-9" };

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof VARIANTS;
  size?: keyof typeof SIZES;
  busy?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({ variant = "secondary", size = "md", busy, className, children, disabled, ...props }: ButtonProps) {
  return (
    <button
      type="button"
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md font-medium disabled:opacity-50",
        VARIANTS[variant],
        variant !== "link" && SIZES[size],
        className,
      )}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...props}
    >
      {busy && <Loader2 aria-hidden className="size-4 animate-spin" />}
      {children}
    </button>
  );
}

export const fieldClass =
  "w-full rounded-md border border-input-border bg-background px-3 py-2 text-sm placeholder:text-muted";

export function Badge({ children, className, title }: { children: ReactNode; className?: string; title?: string }) {
  return (
    <span
      title={title}
      className={cn("inline-flex items-center gap-1 rounded-md bg-surface-2 px-1.5 py-0.5 text-xs font-medium", className)}
    >
      {children}
    </span>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <p role="status" className="flex items-center gap-2 p-3 text-sm text-muted">
      <Loader2 aria-hidden className="size-4 animate-spin" />
      {label}
    </p>
  );
}

export function Banner({ tone, children }: { tone: "warning" | "danger" | "info" | "success"; children: ReactNode }) {
  const tones = {
    warning: "bg-warning-bg border-warning",
    danger: "bg-danger-bg border-danger",
    info: "bg-clarity-bg border-clarity",
    success: "bg-success-bg border-success",
  };
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={cn("rounded-lg border-l-4 px-3 py-2 text-sm", tones[tone])}>
      {children}
    </div>
  );
}

export function Dialog({
  open,
  onClose,
  title,
  children,
  wide,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <Radix.Root open={open} onOpenChange={(next) => !next && onClose()}>
      <Radix.Portal>
        <Radix.Overlay className="fixed inset-0 z-60 bg-black/40" />
        <Radix.Content
          aria-describedby={undefined}
          className={cn(
            "dialog-paper fixed top-1/2 left-1/2 z-60 max-h-[90vh] w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-border bg-background p-5",
            wide ? "max-w-3xl" : "max-w-md",
          )}
        >
          <div className="dialog-heading mb-3 flex justify-between gap-3">
            <Radix.Title className="text-lg font-semibold">{title}</Radix.Title>
            <Radix.Close asChild>
              <Button variant="ghost" size="icon" aria-label={fr.common.close} title={fr.common.close}>
                <X aria-hidden className="size-5" />
              </Button>
            </Radix.Close>
          </div>
          {children}
        </Radix.Content>
      </Radix.Portal>
    </Radix.Root>
  );
}
