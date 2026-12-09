// The app's small UI kit (design-token classes only: bg-card, border-border, text-muted-foreground, ...).
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Database, Info, Loader2, X } from "lucide-react";
import { createContext, useCallback, useContext, useId, useState, type ReactNode } from "react";
import { when } from "../lib/format";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

export function PageHeader({ title, subtitle, icon, right }: { title: string; subtitle?: ReactNode; icon?: ReactNode; right?: ReactNode }) {
  return (
    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: "easeOut" }}
      className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div className="flex min-w-0 items-start gap-3">
        {icon && <div className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-primary/15 text-primary">{icon}</div>}
        <div className="min-w-0">
          <h1 className="text-[length:var(--text-ui-2xl)] font-bold leading-tight tracking-tight">{title}</h1>
          {subtitle && <p className="mt-1 max-w-4xl text-[length:var(--text-ui-sm)] text-muted-foreground">{subtitle}</p>}
        </div>
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </motion.div>
  );
}

export function Card({ title, subtitle, actions, children, className, testId }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children?: ReactNode; className?: string; testId?: string;
}) {
  return (
    <motion.section data-testid={testId} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.45, ease: "easeOut" }}
      className={cx("rounded-[var(--radius)] border border-border bg-card p-4 shadow-sm", className)}>
      {(title || actions) && (
        <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
          <div>
            {title && <h2 className="text-[length:var(--text-ui-md)] font-semibold">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-[length:var(--text-ui-xs)] text-muted-foreground">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
      )}
      {children}
    </motion.section>
  );
}

const TONES: Record<string, string> = {
  neutral: "bg-muted text-muted-foreground border-border",
  success: "bg-success/15 text-success border-success/30",
  warning: "bg-warning/15 text-warning border-warning/30",
  danger: "bg-destructive/15 text-destructive border-destructive/30",
  info: "bg-info/15 text-info border-info/30",
  primary: "bg-primary/15 text-primary border-primary/30",
};

export function Badge({ tone = "neutral", children, title, testId }: { tone?: string; children: ReactNode; title?: string; testId?: string }) {
  return (
    <span title={title} data-testid={testId}
      className={cx("inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[length:var(--text-ui-xs)] font-semibold", TONES[tone] ?? TONES.neutral)}>
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, string> = {
  PUBLISHED: "success", SUCCEEDED: "success", PASS: "success", PASSED: "success", APPROVED: "success", RESOLVED: "success", SENT: "success", DONE: "success",
  READY: "success", RETAINED: "success",
  PUBLISHING: "info", RUNNING: "info", QUEUED: "info", VALIDATED: "info", RECEIVED: "info", PENDING: "warning", SIMULATED: "info", STARTED: "info",
  WARN: "warning", WAIVED: "warning", SUPERSEDED: "neutral", SKIPPED: "neutral", NOT_RUN: "neutral", NOT_STARTED: "neutral", RETIRED: "neutral",
  VALIDATION_FAILED: "danger", FAIL: "danger", FAILED: "danger", PUBLISH_FAILED: "danger", REJECTED: "danger", BLOCKED: "danger", OPEN: "danger",
  TRIGGER_FAILED: "danger", STORAGE_FAILED: "danger", "NOT READY": "danger",
};

export function StatusBadge({ status, testId }: { status: string | null | undefined; testId?: string }) {
  const s = status ?? "-";
  return <Badge tone={STATUS_TONE[s] ?? "neutral"} testId={testId}>{s.replace(/_/g, " ")}</Badge>;
}

const SEV_TONE: Record<string, string> = { CRITICAL: "danger", HIGH: "danger", MEDIUM: "warning", LOW: "info", INFO: "neutral", WARNING: "warning", ACTION: "warning" };
export function SeverityBadge({ severity }: { severity: string }) {
  return <Badge tone={SEV_TONE[severity] ?? "neutral"}>{severity}</Badge>;
}

export function SourcePill({ source, note }: { source: string | null | undefined; note?: string | null }) {
  if (!source) return null;
  const synthetic = source === "synthetic" || source === "unavailable";
  return (
    <span data-testid="source-pill" title={note ?? undefined}
      className={cx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[length:var(--text-ui-xs)] font-semibold",
        synthetic ? "border-warning/40 bg-warning/15 text-warning" : "border-success/30 bg-success/10 text-success")}>
      <Database size={12} aria-hidden />
      {synthetic ? "Synthetic (degraded)" : source.split("+").map((s) => ({ lakebase: "Lakebase", warehouse: "Unity Catalog", app: "App" }[s] ?? s)).join(" + ")}
    </span>
  );
}

export function Freshness({ period, at, run }: { period?: string | null; at?: string | null; run?: string | null }) {
  if (!period) return null;
  return (
    <span data-testid="freshness" className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted px-2.5 py-1 text-[length:var(--text-ui-xs)] text-muted-foreground">
      Published period <b className="text-foreground">{period}</b> · {when(at)}{run ? ` · run ${run}` : ""}
    </span>
  );
}

export function Button({ children, onClick, variant = "secondary", disabled, busy, icon, type = "button", title, testId, size = "md" }: {
  children?: ReactNode; onClick?: () => void; variant?: "primary" | "secondary" | "ghost" | "danger"; disabled?: boolean; busy?: boolean;
  icon?: ReactNode; type?: "button" | "submit"; title?: string; testId?: string; size?: "sm" | "md";
}) {
  const v = {
    primary: "border-primary bg-primary text-primary-foreground hover:brightness-110",
    secondary: "border-border bg-card text-foreground hover:bg-muted",
    ghost: "border-transparent bg-transparent text-foreground hover:bg-muted",
    danger: "border-destructive/50 bg-destructive/15 text-destructive hover:bg-destructive/25",
  }[variant];
  return (
    <motion.button whileTap={{ scale: 0.97 }} transition={{ type: "spring", stiffness: 520, damping: 30 }} type={type} title={title}
      data-testid={testId} onClick={onClick} disabled={disabled || busy}
      className={cx("inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md border font-semibold transition disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "px-2 py-1 text-[length:var(--text-ui-xs)]" : "px-3 py-1.5 text-[length:var(--text-ui-sm)]", v)}>
      {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : icon}
      {children}
    </motion.button>
  );
}

export function Segmented<T extends string>({ value, options, onChange, label, testId }: {
  value: T; options: { value: T; label: ReactNode }[]; onChange: (v: T) => void; label: string; testId?: string;
}) {
  const id = useId();
  return (
    <div role="radiogroup" aria-label={label} data-testid={testId} className="inline-flex rounded-lg border border-border bg-muted p-0.5">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button key={o.value} type="button" role="radio" aria-checked={active} onClick={() => onChange(o.value)}
            data-testid={testId ? `${testId}-${o.value}` : undefined}
            className={cx("relative rounded-md px-2.5 py-1 text-[length:var(--text-ui-xs)] font-semibold transition-colors",
              active ? "text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
            {active && <motion.span layoutId={`${id}-thumb`} transition={{ type: "spring", stiffness: 500, damping: 30 }} className="absolute inset-0 rounded-md bg-primary" />}
            <span className="relative">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export function Select({ label, value, onChange, options, name, testId }: {
  label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[]; name?: string; testId?: string;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground">
      {label}
      <select name={name ?? label} value={value} data-testid={testId} onChange={(e) => onChange(e.target.value)}
        className="rounded-md border border-border bg-card px-2 py-1 text-[length:var(--text-ui-sm)] text-foreground">
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
    </label>
  );
}

export function StatTile({ label, value, sub, tone, testId, icon }: { label: string; value: ReactNode; sub?: ReactNode; tone?: string; testId?: string; icon?: ReactNode }) {
  const bar = { good: "bg-success", warn: "bg-warning", bad: "bg-destructive", na: "bg-border", info: "bg-info" }[tone ?? "na"] ?? "bg-border";
  return (
    <motion.div data-testid={testId} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4, ease: "easeOut" }}
      whileHover={{ y: -2 }} className="relative overflow-hidden rounded-[var(--radius)] border border-border bg-card p-3.5">
      <span className={cx("absolute inset-y-0 left-0 w-1", bar)} />
      <div className="flex items-center justify-between gap-2 text-[length:var(--text-ui-xs)] font-semibold uppercase tracking-wide text-muted-foreground">
        <span>{label}</span>{icon}
      </div>
      <div className="num mt-1 text-[length:var(--text-ui-xl)] font-bold">{value}</div>
      {sub && <div className="mt-1 text-[length:var(--text-ui-xs)] text-muted-foreground">{sub}</div>}
    </motion.div>
  );
}

export interface Col<T> { key: string; label: ReactNode; align?: "left" | "right" | "center"; render?: (row: T) => ReactNode; className?: string }

export function DataTable<T extends Record<string, unknown>>({ columns, rows, empty = "No rows", testId, rowKey, dense, onRow, highlight }: {
  columns: Col<T>[]; rows: T[]; empty?: string; testId?: string; rowKey?: (r: T, i: number) => string; dense?: boolean;
  onRow?: (r: T) => void; highlight?: (r: T) => boolean;
}) {
  return (
    <div className="overflow-x-auto rounded-md border border-border" data-testid={testId}>
      <table className="w-full border-collapse text-[length:var(--text-ui-sm)]">
        <thead className="bg-muted/60 text-[length:var(--text-ui-xs)] uppercase tracking-wide text-muted-foreground">
          <tr>{columns.map((c) => <th key={c.key} className={cx("whitespace-nowrap px-2.5 py-2 font-semibold", c.align === "right" ? "text-right" : c.align === "center" ? "text-center" : "text-left")}>{c.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={columns.length} className="px-3 py-6 text-center text-muted-foreground">{empty}</td></tr>}
          {rows.map((r, i) => (
            <tr key={rowKey ? rowKey(r, i) : i} onClick={onRow ? () => onRow(r) : undefined}
              className={cx("border-t border-border/70", onRow && "cursor-pointer hover:bg-muted/50", highlight?.(r) && "bg-primary/5")}>
              {columns.map((c) => (
                <td key={c.key} className={cx(dense ? "px-2.5 py-1.5" : "px-2.5 py-2", c.align === "right" ? "num text-right" : c.align === "center" ? "text-center" : "", c.className)}>
                  {c.render ? c.render(r) : String(r[c.key] ?? "-")}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-6 text-muted-foreground" role="status">
      <Loader2 size={16} className="animate-spin" aria-hidden /> {label}...
    </div>
  );
}

export function ErrorNote({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-[length:var(--text-ui-sm)]">
      <AlertTriangle size={16} className="mt-0.5 shrink-0 text-warning" aria-hidden />
      <div className="flex-1">{error}</div>
      {onRetry && <Button size="sm" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warning" | "success" }) {
  const cls = { info: "border-info/30 bg-info/10", warning: "border-warning/40 bg-warning/10", success: "border-success/30 bg-success/10" }[tone];
  const Icon = tone === "success" ? CheckCircle2 : tone === "warning" ? AlertTriangle : Info;
  return (
    <div className={cx("flex items-start gap-2 rounded-md border p-2.5 text-[length:var(--text-ui-sm)]", cls)}>
      <Icon size={15} className={cx("mt-0.5 shrink-0", tone === "success" ? "text-success" : tone === "warning" ? "text-warning" : "text-info")} aria-hidden />
      <div className="flex-1">{children}</div>
    </div>
  );
}

export function Modal({ open, title, onClose, children, testId }: { open: boolean; title: ReactNode; onClose: () => void; children: ReactNode; testId?: string }) {
  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 grid place-items-center p-4">
          <motion.div className="absolute inset-0 bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.div role="dialog" aria-modal aria-label={typeof title === "string" ? title : "dialog"} data-testid={testId}
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8 }}
            transition={{ type: "spring", stiffness: 260, damping: 28 }}
            className="relative w-full max-w-lg rounded-[var(--radius)] border border-border bg-card p-5 shadow-2xl">
            <div className="mb-3 flex items-start justify-between gap-3">
              <h3 className="text-[length:var(--text-ui-lg)] font-bold">{title}</h3>
              <button type="button" aria-label="Close" onClick={onClose} className="rounded p-1 text-muted-foreground hover:bg-muted"><X size={16} /></button>
            </div>
            {children}
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

type Toast = { id: number; text: string; tone: "success" | "error" };
const ToastCtx = createContext<(text: string, tone?: "success" | "error") => void>(() => undefined);
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, tone: "success" | "error" = "success") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, tone }]);
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 5200);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[min(92vw,420px)] flex-col gap-2">
        <AnimatePresence>
          {items.map((t) => (
            <motion.div key={t.id} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 40 }}
              className={cx("pointer-events-auto rounded-md border p-3 text-[length:var(--text-ui-sm)] shadow-lg",
                t.tone === "success" ? "border-success/40 bg-card" : "border-destructive/50 bg-card")} data-testid={`toast-${t.tone}`}>
              {t.text}
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-[length:var(--text-ui-xs)] font-semibold text-muted-foreground">
      <span className="mb-1 block">{label}</span>
      {children}
    </label>
  );
}

export const inputCls = "w-full rounded-md border border-border bg-background px-2.5 py-1.5 text-[length:var(--text-ui-sm)] text-foreground";

export function Delta({ v, invert, fmt }: { v: number | null | undefined; invert?: boolean; fmt: (x: number) => string }) {
  if (v === null || v === undefined) return <span className="text-muted-foreground">n/a</span>;
  const good = invert ? v <= 0 : v >= 0;
  return <span className={cx("num font-semibold", v === 0 ? "text-muted-foreground" : good ? "text-success" : "text-destructive")}>{fmt(v)}</span>;
}
