"use client";
import { createContext, useCallback, useContext, useId, useState, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import type { BlogStatus } from "@/types/api";

const cx = (...a: (string | false | undefined | null)[]) => a.filter(Boolean).join(" ");

type Variant = "primary" | "secondary" | "ghost" | "danger";
export function Button({ variant = "secondary", loading, className, children, disabled, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; loading?: boolean }) {
  const v = {
    primary: "bg-accent text-white hover:bg-accent-hover", secondary: "bg-surface text-ink border border-line hover:bg-canvas",
    ghost: "text-ink-soft hover:bg-line/50", danger: "bg-danger text-white hover:opacity-90",
  }[variant];
  return (
    <button {...p} disabled={disabled || loading} aria-busy={loading || undefined}
      className={cx("inline-flex items-center justify-center gap-2 rounded-md px-3.5 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50", v, className)}>
      {loading && <Spinner size={14} />}{children}
    </button>
  );
}

export function Spinner({ size = 16 }: { size?: number }) {
  return <svg role="status" aria-label="Loading" width={size} height={size} viewBox="0 0 24 24" className="animate-spin"><circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="3" opacity=".25" /><path d="M21 12a9 9 0 0 0-9-9" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" /></svg>;
}

export function Card({ title, action, children, className }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-lg border border-line bg-surface shadow-card", className)}>
      {(title || action) && <header className="flex items-center justify-between border-b border-line px-4 py-3"><h2 className="text-sm font-semibold text-ink">{title}</h2>{action}</header>}
      <div className="p-4">{children}</div>
    </section>
  );
}

const TONES = { neutral: "bg-line/60 text-ink-soft", accent: "bg-accent-soft text-accent", ok: "bg-ok-soft text-ok", warn: "bg-warn-soft text-warn", danger: "bg-danger-soft text-danger" };
export type Tone = keyof typeof TONES;
export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return <span title={title} className={cx("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium", TONES[tone])}>{children}</span>;
}

const STATUS: Record<BlogStatus, { label: string; tone: Tone }> = {
  researching: { label: "Researching", tone: "accent" }, writing: { label: "Writing", tone: "accent" }, review_required: { label: "Review required", tone: "warn" },
  draft: { label: "Draft", tone: "neutral" }, approved: { label: "Approved", tone: "ok" }, scheduled: { label: "Scheduled", tone: "accent" },
  published: { label: "Published", tone: "ok" }, archived: { label: "Archived", tone: "neutral" }, failed: { label: "Failed", tone: "danger" },
};
export function StatusBadge({ status }: { status: BlogStatus }) { const s = STATUS[status] ?? { label: status, tone: "neutral" as Tone }; return <Badge tone={s.tone}>{s.label}</Badge>; }

export function Field({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: (id: string, describedBy: string | undefined) => ReactNode }) {
  const id = useId(); const d = error || hint ? `${id}-d` : undefined;
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-sm font-medium text-ink">{label}</label>
      {children(id, d)}
      {error ? <p id={d} role="alert" className="text-xs text-danger">{error}</p> : hint ? <p id={d} className="text-xs text-ink-faint">{hint}</p> : null}
    </div>
  );
}
const field = "rounded-md border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-faint focus:border-accent";
/** Controls fill their container unless the caller sets an explicit width (otherwise `w-full` would override `w-48`). */
const fw = (c?: string) => (/(^|\s)(min-w|max-w|w)-/.test(c ?? "") ? "" : "w-full");
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={cx(field, fw(p.className), p.className)} />;
export const Textarea = (p: TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={cx(field, fw(p.className), "min-h-24", p.className)} />;
export const Select = (p: SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={cx(field, fw(p.className), p.className)} />;

export function Alert({ tone = "warn", title, children }: { tone?: "warn" | "danger" | "ok" | "neutral"; title?: string; children?: ReactNode }) {
  const t = { warn: "bg-warn-soft text-warn", danger: "bg-danger-soft text-danger", ok: "bg-ok-soft text-ok", neutral: "bg-line/50 text-ink-soft" }[tone];
  return <div role={tone === "danger" ? "alert" : "status"} className={cx("rounded-md px-3 py-2 text-sm", t)}>{title && <p className="font-medium">{title}</p>}{children && <div className={title ? "mt-0.5" : ""}>{children}</div>}</div>;
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-line px-6 py-10 text-center"><p className="font-medium text-ink">{title}</p>{children && <div className="mt-1 text-sm text-ink-soft">{children}</div>}</div>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; badge?: ReactNode }[]; value: T; onChange: (t: T) => void }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-medium", value === t.id ? "border-accent text-ink" : "border-transparent text-ink-soft hover:text-ink")}>
          {t.label}{t.badge}
        </button>
      ))}
    </div>
  );
}

interface Toast { id: number; tone: "ok" | "danger" | "neutral"; text: string }
const ToastCtx = createContext<(tone: Toast["tone"], text: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((tone: Toast["tone"], text: string) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, tone, text }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="fixed bottom-4 right-4 z-50 space-y-2">
        {items.map((t) => <div key={t.id} className={cx("max-w-sm rounded-md px-4 py-2.5 text-sm shadow-lg", t.tone === "ok" ? "bg-ok text-white" : t.tone === "danger" ? "bg-danger text-white" : "bg-ink text-white")}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}

export const fmtDate = (s: string | null | undefined) => (s ? new Date(s).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "unknown");
export const fmtDateTime = (s: string | null | undefined) => (s ? new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
export const money = (n: number) => `$${n.toFixed(n < 1 ? 4 : 2)}`;
export { cx };
