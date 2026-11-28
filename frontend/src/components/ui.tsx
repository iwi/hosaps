import type { ButtonHTMLAttributes, ReactNode } from "react";

export function Button({
  variant = "primary", className = "", ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "quiet" }) {
  const styles = {
    primary: "bg-brass text-ink hover:bg-brass-2 font-medium",
    ghost: "border border-line text-paper hover:border-paper-3",
    quiet: "text-paper-2 hover:text-paper",
  }[variant];
  return (
    <button
      className={`inline-flex items-center justify-center gap-2 rounded-sm px-4 py-2 text-sm transition-colors disabled:opacity-50 disabled:pointer-events-none ${styles} ${className}`}
      {...props}
    />
  );
}

export function PageTitle({ eyebrow, children, aside }: { eyebrow?: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && <p className="eyebrow mb-2">{eyebrow}</p>}
        <h1 className="font-display text-3xl sm:text-4xl font-light tracking-tight">{children}</h1>
      </div>
      {aside}
    </div>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="border-t border-line pt-3">
      <p className="eyebrow">{label}</p>
      <p className="font-display text-3xl font-light tabular mt-1">{value}</p>
      {hint && <p className="text-xs text-paper-3 mt-1">{hint}</p>}
    </div>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <p role="alert" className="border-l-2 border-bad bg-bad/10 px-3 py-2 text-sm text-paper">
      {error instanceof Error ? error.message : String(error)}
    </p>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return <p className="text-paper-3 text-sm animate-pulse">{label}…</p>;
}

export function StatusPill({ status }: { status: string }) {
  const tone: Record<string, string> = {
    matched: "text-ok border-ok/40", manual: "text-ok border-ok/40",
    pending: "text-paper-3 border-line", ambiguous: "text-warn border-warn/40",
    unmatched: "text-bad border-bad/40", ignored: "text-paper-3 border-line",
  };
  return (
    <span className={`inline-block rounded-full border px-2 py-0.5 text-[0.7rem] uppercase tracking-wider ${tone[status] ?? "text-paper-3 border-line"}`}>
      {status}
    </span>
  );
}
