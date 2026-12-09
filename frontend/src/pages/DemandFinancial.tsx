import { PieChart } from "lucide-react";
import { Bar, CartesianGrid, Cell, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { HierarchyFilters, PageState, SourceBar, chartColors, tooltipStyle, useFilters } from "../components/common";
import { Badge, Card, DataTable, Delta, PageHeader, Segmented, Select, StatTile } from "../components/ui";
import { qs, useApi } from "../lib/api";
import { monthLabel, num, pct, usd, usdM, usdSigned } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function DvF({ f, set }: { f: Record<string, string>; set: (k: string, v: string) => void }) {
  const q = useApi<R>(`/api/demand-financial${qs({ ...f, tab: undefined, adjusted: f.adjusted || "true" })}`);
  return (
    <PageState q={q}>{(d) => {
      const fy = d.fy;
      return (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2"><SourceBar source={q.source} note={q.note} period={d.published_period} at={d.published_at} />
            <Badge>Actuals through {d.actual_cutoff} (ERP) · finance validated through {d.fin_published_period}</Badge></div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6" data-testid="dvf-tiles">
            <StatTile label="YTD actual sales" value={usdM(fy.ytd_actual)} tone="info" sub={`Jan to ${d.actual_cutoff}`} />
            <StatTile label="ROY forecast (L0)" value={usdM(fy.roy_forecast)} tone="info" sub={d.adjusted ? `incl. ${usdM(fy.adjustments)} adjustments` : "excl. adjustments"} />
            <StatTile label="Full-year outlook" value={usdM(fy.fy_outlook)} tone="info" sub={`${num(fy.units)} units · ASP ${usd(fy.asp)}`} testId="dvf-fy-outlook" />
            <StatTile label="vs Budget" value={usdSigned(fy.dp_vs_budget)} tone={fy.dp_vs_budget >= 0 ? "good" : "bad"} sub={`Budget ${usdM(fy.budget)} · ${pct(fy.dp_vs_budget_pct, 1, true)}`} />
            <StatTile label="vs Projection" value={usdSigned(fy.dp_vs_projection)} tone={fy.dp_vs_projection >= 0 ? "good" : "warn"} sub={`Projection ${usdM(fy.projection)} · ${pct(fy.dp_vs_projection_pct, 1, true)}`} />
            <StatTile label="vs LRFP / YoY" value={usdSigned(fy.dp_vs_lrfp)} tone={fy.dp_vs_lrfp >= 0 ? "good" : "bad"} sub={`LRFP ${usdM(fy.lrfp)} · YoY ${pct(fy.yoy_pct, 1, true)} · PY ASP ${usd(fy.py_asp)}`} />
          </div>
          <Card title="Monthly demand plan vs financial expectations" subtitle="Bars: demand plan (solid = actual months, light = forecast); lines: budget, projection, prior year">
            <div className="h-80">
              <ResponsiveContainer>
                <ComposedChart data={d.months.map((m: R) => ({ ...m, m: monthLabel(m.month) }))}>
                  <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                  <XAxis dataKey="m" /><YAxis tickFormatter={(v) => `${(v / 1e6).toFixed(0)}M`} width={48} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => usdM(v, 2)} />
                  <Legend />
                  <Bar dataKey="demand_plan" name="Demand plan (L0)" radius={[3, 3, 0, 0]}>
                    {d.months.map((m: R) => <Cell key={m.month} fill={chartColors[0]} fillOpacity={m.is_actual ? 1 : 0.45} />)}
                  </Bar>
                  <Line dataKey="budget" name="Budget" stroke={chartColors[1]} strokeWidth={2} dot={false} />
                  <Line dataKey="projection" name="Projection" stroke={chartColors[3]} strokeWidth={2} strokeDasharray="5 4" dot={false} />
                  <Line dataKey="py" name="Prior year" stroke={chartColors[2]} strokeWidth={1.5} dot={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <div className="grid gap-4 2xl:grid-cols-2">
            <Card title="Monthly detail" testId="dvf-monthly">
              <DataTable dense rows={d.months} rowKey={(r: R) => r.month} columns={[
                { key: "month", label: "Month", render: (r: R) => <span>{r.month} {r.is_actual ? <Badge tone="success">A</Badge> : <Badge tone="info">F</Badge>}</span> },
                { key: "demand_plan", label: "Demand plan", align: "right", render: (r: R) => usdM(r.demand_plan, 2) },
                { key: "units", label: "Volume", align: "right", render: (r: R) => num(r.units) },
                { key: "asp", label: "ASP", align: "right", render: (r: R) => usd(r.asp) },
                { key: "budget", label: "Budget", align: "right", render: (r: R) => usdM(r.budget, 2) },
                { key: "dp_vs_budget_pct", label: "vs Bud %", align: "right", render: (r: R) => <Delta v={r.dp_vs_budget_pct} fmt={(x) => pct(x, 1, true)} /> },
                { key: "projection", label: "Projection", align: "right", render: (r: R) => usdM(r.projection, 2) },
                { key: "dp_vs_projection_pct", label: "vs Proj %", align: "right", render: (r: R) => <Delta v={r.dp_vs_projection_pct} fmt={(x) => pct(x, 1, true)} /> },
                { key: "fin_actual", label: "Fin. actual", align: "right", render: (r: R) => usdM(r.fin_actual, 2) },
                { key: "yoy_pct", label: "YoY", align: "right", render: (r: R) => <Delta v={r.yoy_pct} fmt={(x) => pct(x, 1, true)} /> },
              ]} />
            </Card>
            <Card title={`Full year by ${d.by}`} testId="dvf-breakdown" actions={<Select label="By" name="by" value={f.by || "franchise"} onChange={(v) => set("by", v)}
              options={[{ value: "region", label: "Region" }, { value: "country", label: "Country" }, { value: "franchise", label: "Franchise" }, { value: "bu", label: "BU" }]} />}>
              <DataTable dense rows={d.breakdown} rowKey={(r: R) => r.code} columns={[
                { key: "label", label: "Member", render: (r: R) => <b>{r.label}</b> },
                { key: "ytd_actual", label: "YTD", align: "right", render: (r: R) => usdM(r.ytd_actual) },
                { key: "roy_forecast", label: "ROY", align: "right", render: (r: R) => usdM(r.roy_forecast) },
                { key: "fy_outlook", label: "FY outlook", align: "right", render: (r: R) => usdM(r.fy_outlook) },
                { key: "budget", label: "Budget", align: "right", render: (r: R) => usdM(r.budget) },
                { key: "dp_vs_budget", label: "vs Budget", align: "right", render: (r: R) => <Delta v={r.dp_vs_budget} fmt={(x) => usdSigned(x)} /> },
                { key: "dp_vs_projection", label: "vs Proj", align: "right", render: (r: R) => <Delta v={r.dp_vs_projection} fmt={(x) => usdSigned(x)} /> },
                { key: "lrfp", label: "LRFP", align: "right", render: (r: R) => usdM(r.lrfp) },
                { key: "yoy_pct", label: "YoY", align: "right", render: (r: R) => <Delta v={r.yoy_pct} fmt={(x) => pct(x, 1, true)} /> },
                { key: "asp", label: "ASP", align: "right", render: (r: R) => usd(r.asp) },
              ]} />
            </Card>
          </div>
        </div>
      );
    }}</PageState>
  );
}

function Quarterly({ f }: { f: Record<string, string> }) {
  const q = useApi<R>(`/api/quarterly${qs({ region: f.region, country: f.country, franchise: f.franchise, bu: f.bu, adjusted: f.adjusted || "true" })}`);
  return (
    <PageState q={q}>{(d) => (
      <div className="space-y-4">
        <SourceBar source={q.source} note={q.note} period={d.published_period} at={d.published_at} />
        <Card title="Quarterly phasing: demand plan vs budget vs prior year (§8.2)" subtitle="Where the plan is expected to exceed or fall short of the financial commitment">
          <div className="h-72">
            <ResponsiveContainer>
              <ComposedChart data={d.quarters}>
                <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                <XAxis dataKey="quarter" /><YAxis tickFormatter={(v) => `${(v / 1e6).toFixed(0)}M`} width={52} />
                <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => usdM(v)} /><Legend />
                <Bar dataKey="py_actual" name="Prior-year actual" fill={chartColors[2]} radius={[3, 3, 0, 0]} />
                <Bar dataKey="budget" name="Budget" fill={chartColors[1]} radius={[3, 3, 0, 0]} />
                <Bar dataKey="demand_plan" name="Demand plan" fill={chartColors[0]} radius={[3, 3, 0, 0]} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card title="Quarterly analysis" testId="quarterly-table">
          <DataTable rows={[...d.quarters, d.fy]} rowKey={(r: R) => r.quarter} columns={[
            { key: "quarter", label: "Quarter", render: (r: R) => <b>{r.quarter}</b> },
            { key: "py_actual", label: "PY actual", align: "right", render: (r: R) => usdM(r.py_actual) },
            { key: "budget", label: "Budget", align: "right", render: (r: R) => usdM(r.budget) },
            { key: "demand_plan", label: "Demand plan", align: "right", render: (r: R) => usdM(r.demand_plan) },
            { key: "dp_vs_budget", label: "DP vs Budget", align: "right", render: (r: R) => <Delta v={r.dp_vs_budget} fmt={(x) => usdSigned(x)} /> },
            { key: "dp_vs_budget_pct", label: "%", align: "right", render: (r: R) => <Delta v={r.dp_vs_budget_pct} fmt={(x) => pct(x, 1, true)} /> },
            { key: "budget_vs_py", label: "Budget vs PY", align: "right", render: (r: R) => <Delta v={r.budget_vs_py} fmt={(x) => usdSigned(x)} /> },
            { key: "budget_vs_py_pct", label: "%", align: "right", render: (r: R) => pct(r.budget_vs_py_pct, 1, true) },
            { key: "budget_phasing_pct", label: "Budget phasing", align: "right", render: (r: R) => pct(r.budget_phasing_pct) },
            { key: "dp_phasing_pct", label: "Plan phasing", align: "right", render: (r: R) => pct(r.dp_phasing_pct) },
            { key: "dp_growth_pct", label: "Growth vs PY", align: "right", render: (r: R) => <Delta v={r.dp_growth_pct} fmt={(x) => pct(x, 1, true)} /> },
            { key: "verdict", label: "", render: (r: R) => r.verdict ? <Badge tone={r.dp_vs_budget > 0 ? "success" : "warning"}>{r.verdict}</Badge> : <Badge tone="info">LRFP next FY {usdM(r.lrfp_next_fy)} ({pct(r.next_year_growth_expectation, 1, true)})</Badge> },
          ]} />
        </Card>
      </div>
    )}</PageState>
  );
}

export default function DemandFinancial() {
  const [f, set] = useFilters(["tab", "by", "adjusted", "region", "country", "franchise", "bu"], { tab: "dvf", by: "franchise", adjusted: "true" });
  return (
    <div data-testid="page-demand-financial">
      <PageHeader title="Demand vs Financial" icon={<PieChart size={18} />}
        subtitle="The latest demand plan (L0) against budget, projection, LRFP and prior year (§8.1), and its quarterly phasing (§8.2). Grain-safe: product-level plans are aggregated up to the finance grain before they meet financial data." />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Segmented label="View" value={(f.tab || "dvf") as "dvf"} onChange={(v) => set("tab", v)} testId="dvf-tab"
          options={[{ value: "dvf" as const, label: "Demand vs Financial" }, { value: "quarterly" as "dvf", label: "Quarterly" }]} />
        <Segmented label="Adjustments" value={(f.adjusted || "true") as "true"} onChange={(v) => set("adjusted", v)}
          options={[{ value: "true" as const, label: "With adjustments" }, { value: "false" as "true", label: "Without" }]} />
        <HierarchyFilters f={f} set={set} />
      </div>
      {f.tab === "quarterly" ? <Quarterly f={f} /> : <DvF f={f} set={set} />}
    </div>
  );
}
