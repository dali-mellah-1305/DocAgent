const relative = new Intl.RelativeTimeFormat("fr", { numeric: "auto" });

export function timeAgo(iso: string, now = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
  ];
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return relative.format(Math.min(0, seconds), "second");
}

export const dateTime = (iso: string) =>
  new Intl.DateTimeFormat("fr", { dateStyle: "short", timeStyle: "short" }).format(new Date(iso));

export const cn = (...classes: (string | false | null | undefined)[]) => classes.filter(Boolean).join(" ");
