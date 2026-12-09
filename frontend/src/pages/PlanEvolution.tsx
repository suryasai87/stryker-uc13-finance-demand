import { Activity, CheckCircle2, CircleAlert } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { PageState, SourceBar, chartColors, tooltipStyle, useFilters, useOptions } from "../components/common";
import { Badge, Card, DataTable, Delta, PageHeader, Segmented, Select } from "../components/ui";
import { qs, useApi } from "../lib/api";
import { monthLabel, num, pct, usd, usdM, usdSigned } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;
const LCOL: Record<string, string> = { L0: chartColors[0], L1: chartColors[1], L2: chartColors[3] };

export function Waterfall({ steps }: { steps: R[] }) {
  const ends = steps.map((s) => s.end);
  const lows = steps.map((s) => (s.kind === "total" ? s.end : s.base));
  const span = Math.max(...ends) - Math.min(...lows);
  const lo = Math.min(...lows) - Math.max(span * 1.2, 1e6);
  const hi = Math.max(...ends) + Math.max(span * 0.35, 5e5);
  const data = steps.map((s) => {
    const base = s.kind === "total" ? lo : s.base;
    return { name: s.label, invisible: base, visible: Math.max(s.end - base, (hi - lo) * 0.004), value: s.value, kind: s.kind };
  });
  const fill = (k: string) => (k === "total" ? "hsl(var(--info))" : k === "decrease" ? "hsl(var(--destructive))" : k === "increase" ? "hsl(var(--success))" : "hsl(var(--border))");
  return (
    <div className="h-80" data-testid="waterfall">
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 24, right: 12, left: 6, bottom: 4 }}>
          <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey="name" interval={0} tick={{ fontSize: 11 }} />
          <YAxis domain={[lo, hi]} allowDataOverflow tickFormatter={(v) => `${(v / 1e6).toFixed(0)}M`} width={56} />
          <Tooltip contentStyle={tooltipStyle} formatter={(_v: any, _n: any, p: R) => [usd(p.payload.value), p.payload.name]} />
          <Bar dataKey="invisible" stackId="w" fill="transparent" isAnimationActive={false} />
          <Bar dataKey="visible" stackId="w" radius={[3, 3, 0, 0]}>
            {data.map((d) => <Cell key={d.name} fill={fill(d.kind)} />)}
            <LabelList dataKey="value" position="top" formatter={(v: any) => (Math.abs(v) > 1e8 ? usdM(v) : usdSigned(v))} style={{ fill: "hsl(var(--foreground))", fontSize: 11, fontWeight: 600 }} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function Decomposition({ f, set }: { f: Record<string, string>; set: (k: string, v: string) => void }) {
  const opts = useOptions();
  const q = useApi<R>(`/api/decomposition${qs({ comparison: f.comparison || "L1_L0", franchise: f.franchise, bu: f.bu })}`);
  return (
    <Card title="Forecast change decomposition (§8.4)" subtitle="Actualization, base business revision, NPI revision and other planning adjustments; the movements must reconcile with the overall change"
      testId="decomposition" actions={<>
        <Segmented label="Comparison" value={(f.comparison || "L1_L0") as "L1_L0"} onChange={(v) => set("comparison", v)} testId="dec-comparison"
          options={[{ value: "L1_L0" as const, label: "L1 to L0" }, { value: "L2_L1" as "L1_L0", label: "L2 to L1" }, { value: "L2_L0" as "L1_L0", label: "L2 to L0" }]} />
        <Select label="Franchise" name="dfranchise" value={f.franchise ?? ""} onChange={(v) => set("franchise", v)}
          options={[{ value: "", label: "All" }, ...(opts?.franchises ?? []).map((x) => ({ value: x.code, label: x.label }))]} />
        <Select label="BU" name="dbu" value={f.bu ?? ""} onChange={(v) => set("bu", v)}
          options={[{ value: "", label: "All" }, ...(opts?.bus ?? []).filter((b) => !f.franchise || b.franchise === f.franchise).map((x) => ({ value: x.code, label: x.label }))]} />
      </>}>
      <PageState q={q}>{(d) => (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={d.reconciles ? "success" : "danger"} testId="dec-reconciles">
              {d.reconciles ? <CheckCircle2 size={12} /> : <CircleAlert size={12} />} {d.reconciles ? "Reconciles to the cent" : "Does not reconcile"} · residual {usd(d.residual)}
            </Badge>
            <span className="text-[length:var(--text-ui-sm)]">{d.from_submission} to {d.to_submission} · net movement <b>{usdSigned(d.net_movement)}</b> · main driver <b>{d.main_driver ?? "-"}</b></span>
          </div>
          <Waterfall steps={d.steps} />
          <div className="grid gap-4 xl:grid-cols-2">
            <DataTable dense testId="dec-steps" rows={d.steps} rowKey={(r: R) => r.component} columns={[
              { key: "label", label: "Forecast movement", render: (r: R) => <b>{r.label}</b> },
              { key: "value", label: "Value ($M)", align: "right", render: (r: R) => (r.kind === "total" ? usdM(r.value) : usdSigned(r.value)) },
              { key: "exact", label: "Exact (USD)", align: "right", render: (r: R) => usd(r.value) },
            ]} />
            <DataTable dense testId="dec-by-bu" rows={d.by_bu} rowKey={(r: R) => r.bu_code} columns={[
              { key: "label", label: "Business unit", render: (r: R) => <b>{r.label}</b> },
              { key: "START", label: "Start", align: "right", render: (r: R) => usdM(r.START) },
              { key: "ACTUALIZATION", label: "Actualization", align: "right", render: (r: R) => <Delta v={r.ACTUALIZATION} fmt={(x) => usdSigned(x, 2)} /> },
              { key: "BASE_REVISION", label: "Base", align: "right", render: (r: R) => <Delta v={r.BASE_REVISION} fmt={(x) => usdSigned(x, 2)} /> },
              { key: "NPI_REVISION", label: "NPI", align: "right", render: (r: R) => <Delta v={r.NPI_REVISION} fmt={(x) => usdSigned(x, 2)} /> },
              { key: "OTHER_ADJUSTMENTS", label: "Other", align: "right", render: (r: R) => <Delta v={r.OTHER_ADJUSTMENTS} fmt={(x) => usdSigned(x, 2)} /> },
              { key: "END", label: "End", align: "right", render: (r: R) => usdM(r.END) },
            ]} />
          </div>
        </div>
      )}</PageState>
    </Card>
  );
}

export default function PlanEvolution() {
  const [f, set] = useFilters(["measure", "mode", "efranchise", "comparison", "franchise", "bu", "adjusted"], { measure: "revenue", mode: "monthly", adjusted: "true" });
  const opts = useOptions();
  const q = useApi<R>(`/api/plan-evolution${qs({ franchise: f.efranchise, adjusted: f.adjusted || "true" })}`);
  const measure = f.measure || "revenue";
  const cumulative = f.mode === "cumulative" && measure !== "asp";
  const key = cumulative ? (measure === "units" ? "cum_units" : "cum_revenue") : measure;
  return (
    <div data-testid="page-plan-evolution">
      <PageHeader title="Plan Evolution & Drivers" icon={<Activity size={18} />}
        subtitle="Historical demand-plan submissions retained and compared (§8.3): L0 latest, L1 previous month, L2 two months earlier, each with its own actualization cutoff. Then the drivers of the movement (§8.4)."
        right={q.data && <SourceBar source={q.source} note={q.note} period={q.data.published_period} at={q.data.published_at} />} />
      <PageState q={q}>{(d) => {
        const months = d.series.L0?.map((p: R) => p.month) ?? [];
        const chart = months.map((m: string, i: number) => {
          const row: R = { m: monthLabel(m) };
          for (const s of d.submissions) row[s.label] = d.series[s.label][i][key];
          return row;
        });
        return (
          <div className="space-y-4">
            <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
              <Card title="Full-year outlook by submission" subtitle="Actual months use actual sales; forecast months use each submission's forecast"
                actions={<>
                  <Segmented label="Measure" value={measure as "revenue"} onChange={(v) => set("measure", v)} testId="evo-measure"
                    options={[{ value: "revenue" as const, label: "Revenue" }, { value: "units" as "revenue", label: "Volume" }, { value: "asp" as "revenue", label: "ASP" }]} />
                  <Segmented label="Mode" value={(f.mode || "monthly") as "monthly"} onChange={(v) => set("mode", v)} testId="evo-mode"
                    options={[{ value: "monthly" as const, label: "Monthly" }, { value: "cumulative" as "monthly", label: "Cumulative" }]} />
                  <Select label="Franchise" name="efranchise" value={f.efranchise ?? ""} onChange={(v) => set("efranchise", v)}
                    options={[{ value: "", label: "All" }, ...(opts?.franchises ?? []).map((x) => ({ value: x.code, label: x.label }))]} />
                </>} testId="evolution-chart">
                <div className="h-80">
                  <ResponsiveContainer>
                    <LineChart data={chart}>
                      <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                      <XAxis dataKey="m" /><YAxis width={58} domain={["auto", "auto"]} tickFormatter={(v) => (measure === "revenue" ? `${(v / 1e6).toFixed(0)}M` : measure === "asp" ? `$${(v / 1000).toFixed(1)}k` : num(v))} />
                      <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => (measure === "revenue" ? usdM(v, 2) : measure === "asp" ? usd(v) : num(v))} />
                      <Legend />
                      {d.submissions.map((s: R) => (
                        <ReferenceLine key={`c-${s.label}`} x={monthLabel(s.cutoff_month)} stroke={LCOL[s.label]} strokeDasharray="2 4" label={{ value: `${s.label} cutoff`, fill: LCOL[s.label], fontSize: 10, position: "insideTopLeft" }} />
                      ))}
                      {d.submissions.map((s: R) => <Line key={s.label} dataKey={s.label} name={`${s.label} (${s.cycle_month} cycle)`} stroke={LCOL[s.label]} strokeWidth={2} dot={{ r: 2 }} />)}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </Card>
              <Card title="Submissions retained" testId="evo-submissions">
                <DataTable dense rows={d.submissions} rowKey={(r: R) => r.label} columns={[
                  { key: "label", label: "Sub.", render: (r: R) => <Badge tone="primary">{r.label}</Badge> },
                  { key: "cycle_month", label: "Cycle" },
                  { key: "actual_period", label: "Actual period" },
                  { key: "forecast_period", label: "Forecast period" },
                ]} />
                <div className="mt-3">
                  <DataTable dense testId="evo-comparisons" rows={d.comparisons} rowKey={(r: R) => r.comparison} columns={[
                    { key: "comparison", label: "Compare", render: (r: R) => <b>{r.comparison}</b> },
                    { key: "revenue_change", label: "Revenue", align: "right", render: (r: R) => <Delta v={r.revenue_change} fmt={(x) => usdSigned(x)} /> },
                    { key: "revenue_change_pct", label: "%", align: "right", render: (r: R) => pct(r.revenue_change_pct, 2, true) },
                    { key: "units_change", label: "Volume", align: "right", render: (r: R) => <Delta v={r.units_change} fmt={(x) => (x > 0 ? "+" : "") + num(x)} /> },
                    { key: "asp_change", label: "ASP", align: "right", render: (r: R) => <Delta v={r.asp_change} fmt={(x) => (x > 0 ? "+" : "") + usd(x)} /> },
                  ]} />
                </div>
              </Card>
            </div>
            <Card title="Full-year outlook by business unit and submission" testId="evo-by-bu">
              <DataTable dense rows={d.by_bu} rowKey={(r: R) => r.bu_code} columns={[
                { key: "label", label: "Business unit", render: (r: R) => <b>{r.label}</b> },
                ...d.submissions.slice().reverse().map((s: R) => ({ key: s.label, label: s.label, align: "right" as const, render: (r: R) => usdM(r[s.label]) })),
                { key: "chg", label: "L1 to L0", align: "right", render: (r: R) => <Delta v={r.L0 - r.L1} fmt={(x) => usdSigned(x, 2)} /> },
                { key: "chg2", label: "L2 to L0", align: "right", render: (r: R) => <Delta v={r.L0 - r.L2} fmt={(x) => usdSigned(x, 2)} /> },
              ]} />
            </Card>
            <Decomposition f={f} set={set} />
          </div>
        );
      }}</PageState>
    </div>
  );
}
