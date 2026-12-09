import { Check, Circle, Loader2, X } from "lucide-react";
import type { ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useApi } from "../lib/api";
import { ErrorNote, Freshness, Loading, Select, SourcePill, cx } from "./ui";

export interface Options {
  regions: { code: string; label: string }[]; countries: { code: string; label: string; region: string }[];
  franchises: { code: string; label: string }[]; bus: { code: string; label: string; franchise: string }[]; months: string[];
  template: { worksheet: string; classification: string; mandatory: boolean; required_columns: string[]; optional_columns: string[]; period_rule: string }[];
  checks: { code: string; name: string; requirement: string }[]; mapping_types: Record<string, string>; roles: Record<string, string>;
  demo_period: string; latest_actual_month: string; periods: string[];
}

export function useOptions() {
  return useApi<Options>("/api/options").data;
}

export function useFilters(keys: string[], defaults: Record<string, string> = {}) {
  const [sp, setSp] = useSearchParams();
  const values: Record<string, string> = {};
  for (const k of keys) values[k] = sp.get(k) ?? defaults[k] ?? "";
  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    if (v) n.set(k, v); else n.delete(k);
    if (k === "region") n.delete("country");
    if (k === "franchise") n.delete("bu");
    setSp(n, { replace: true });
  };
  return [values, set] as const;
}

export function HierarchyFilters({ f, set, geo = true, product = true }: { f: Record<string, string>; set: (k: string, v: string) => void; geo?: boolean; product?: boolean }) {
  const o = useOptions();
  if (!o) return null;
  return (
    <>
      {geo && <Select label="Region" name="region" testId="flt-region" value={f.region ?? ""} onChange={(v) => set("region", v)}
        options={[{ value: "", label: "All regions" }, ...o.regions.map((r) => ({ value: r.code, label: r.label }))]} />}
      {geo && <Select label="Country" name="country" testId="flt-country" value={f.country ?? ""} onChange={(v) => set("country", v)}
        options={[{ value: "", label: "All countries" }, ...o.countries.filter((c) => !f.region || c.region === f.region).map((c) => ({ value: c.code, label: c.label }))]} />}
      {product && <Select label="Franchise" name="franchise" testId="flt-franchise" value={f.franchise ?? ""} onChange={(v) => set("franchise", v)}
        options={[{ value: "", label: "All franchises" }, ...o.franchises.map((r) => ({ value: r.code, label: r.label }))]} />}
      {product && <Select label="BU" name="bu" testId="flt-bu" value={f.bu ?? ""} onChange={(v) => set("bu", v)}
        options={[{ value: "", label: "All BUs" }, ...o.bus.filter((b) => !f.franchise || b.franchise === f.franchise).map((b) => ({ value: b.code, label: b.label }))]} />}
    </>
  );
}

export function PageState<T>({ q, children }: { q: { data: T | null; loading: boolean; error: string | null; reload: () => void }; children: (d: T) => ReactNode }) {
  if (q.loading && !q.data) return <Loading />;
  if (!q.data) return <ErrorNote error={q.error ?? "No data"} onRetry={q.reload} />;
  return <>{children(q.data)}</>;
}

export function SourceBar({ source, note, period, at, run }: { source: string | null; note?: string | null; period?: string | null; at?: string | null; run?: string | null }) {
  return (
    <>
      <Freshness period={period} at={at} run={run} />
      <SourcePill source={source} note={note} />
    </>
  );
}

const STAGES: [string, string][] = [["cleansing_status", "Cleanse"], ["format_status", "Format"], ["mapping_status", "Mapping"], ["dq_status", "DQ"], ["publish_status", "Publish"]];

export function StageTracker({ s }: { s: Record<string, unknown> }) {
  return (
    <div className="flex flex-wrap items-center gap-1" data-testid="stage-tracker">
      {STAGES.map(([k, label], i) => {
        const v = String(s[k] ?? "-");
        const ok = ["PASS", "PASSED", "SUCCEEDED", "WARN"].includes(v);
        const bad = ["FAIL", "FAILED", "BLOCKED", "TRIGGER_FAILED"].includes(v);
        const run = ["RUNNING", "QUEUED", "PENDING"].includes(v);
        return (
          <div key={k} className="flex items-center gap-1">
            {i > 0 && <span className="h-px w-3 bg-border" />}
            <span title={`${label}: ${v}`}
              className={cx("inline-flex items-center gap-1 rounded-full border px-1.5 py-0.5 text-[length:var(--text-ui-xs)] font-semibold",
                ok ? (v === "WARN" ? "border-warning/40 text-warning" : "border-success/40 text-success") : bad ? "border-destructive/50 text-destructive" : run ? "border-info/40 text-info" : "border-border text-muted-foreground")}>
              {ok ? <Check size={11} /> : bad ? <X size={11} /> : run ? <Loader2 size={11} className="animate-spin" /> : <Circle size={9} />}
              {label}
            </span>
          </div>
        );
      })}
    </div>
  );
}

export const chartColors = ["hsl(var(--chart-1))", "hsl(var(--chart-2))", "hsl(var(--chart-3))", "hsl(var(--chart-4))", "hsl(var(--chart-5))"];
export const tooltipStyle = { background: "hsl(var(--popover))", border: "1px solid hsl(var(--border))", borderRadius: 8, fontSize: 12, color: "hsl(var(--foreground))" };
