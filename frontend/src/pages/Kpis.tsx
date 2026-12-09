import { BarChart3 } from "lucide-react";
import { Bar, CartesianGrid, ComposedChart, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { HierarchyFilters, PageState, SourceBar, chartColors, tooltipStyle, useFilters, useOptions } from "../components/common";
import { Card, DataTable, Delta, Notice, PageHeader, Segmented, Select, StatTile } from "../components/ui";
import { qs, useApi } from "../lib/api";
import { kpiValue, monthLabel, pct, usdM, usdSigned } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function sub(k: R): string {
  const bits: string[] = [];
  if (k.budget != null && k.unit === "usd" && k.code !== "VMC" && k.code !== "CTS") bits.push(`Budget ${usdM(k.budget)} (${pct(k.var_budget_pct, 1, true)})`);
  if (k.projection != null && k.code === "SALES") bits.push(`Projection ${usdM(k.projection)}`);
  if (k.py != null && k.code === "SALES") bits.push(`PY ${usdM(k.py)} (${pct(k.yoy_pct, 1, true)} YoY)`);
  if (k.pct_of_sales != null) bits.push(`${pct(k.pct_of_sales)} of sales vs budget ${pct(k.budget_pct_of_sales)}`);
  if (k.year_start != null) bits.push(`Year start ${kpiValue(k.unit, k.year_start)}`);
  if (k.prior != null) bits.push(`Prior month ${kpiValue(k.unit, k.prior)}`);
  if (k.target != null) bits.push(`Target ${k.code === "FORECAST_BIAS" ? "±" : ""}${pct(k.target, 0)}`);
  if (k.provision != null && k.code === "NET_INVENTORY") bits.push(`Provision ${usdM(k.provision)}`);
  if (k.as_of) bits.push(`as of ${k.as_of}`);
  return bits.join(" · ");
}

export default function Kpis() {
  const opts = useOptions();
  const [f, set] = useFilters(["month", "view", "by", "region", "country", "franchise", "bu"], { view: "YTD", by: "region" });
  const q = useApi<R>(`/api/kpis${qs(f)}`);
  return (
    <div data-testid="page-kpis">
      <PageHeader title="KPI Performance" icon={<BarChart3 size={18} />}
        subtitle="Operational and financial KPIs (§7) on validated data, compared with Budget, Projection and prior year where applicable, for month, quarter, year-to-date and full year, with drill-down by region, country, franchise and BU."
        right={q.data && <SourceBar source={q.source} note={q.note} period={q.data.published_period} at={q.data.published_at} run={q.data.publish_run_id} />} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select label="Month" name="month" testId="flt-month" value={f.month || q.data?.period || ""} onChange={(v) => set("month", v)} options={(opts?.months ?? []).map((m) => ({ value: m, label: m }))} />
        <Segmented label="Period view" value={(f.view || "YTD") as "MTD"} onChange={(v) => set("view", v)} testId="flt-view"
          options={["MTD", "QTD", "YTD", "FY"].map((v) => ({ value: v as "MTD", label: v }))} />
        <HierarchyFilters f={f} set={set} />
        <Select label="Break down by" name="by" value={f.by || "region"} onChange={(v) => set("by", v)}
          options={[{ value: "region", label: "Region" }, { value: "country", label: "Country" }, { value: "franchise", label: "Franchise" }, { value: "bu", label: "Business unit" }]} />
      </div>
      <PageState q={q}>{(d) => (
        <div className="space-y-4">
          {d.pending_note && <Notice tone="warning">{d.pending_note}</Notice>}
          {d.grain_note && <Notice>{d.grain_note}</Notice>}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4" data-testid="kpi-tiles">
            {d.kpis.map((k: R) => (
              <div key={k.code} title={`${k.definition} | ${k.formula} | ${k.aggregation}`}>
                <StatTile testId={`kpi-${k.code}`} label={k.name} tone={k.status} value={kpiValue(k.unit, k.value)} sub={<>{sub(k)}{k.note ? <div className="italic">{k.note}</div> : null}</>} />
              </div>
            ))}
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Sales: actual vs budget, projection and prior year" subtitle={`Monthly, ${d.window[0]} to ${d.window[d.window.length - 1]} window highlighted by the view`}>
              <div className="h-72">
                <ResponsiveContainer>
                  <ComposedChart data={d.trend.map((t: R) => ({ ...t, m: monthLabel(t.month) }))}>
                    <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                    <XAxis dataKey="m" /><YAxis tickFormatter={(v) => `${(v / 1e6).toFixed(0)}M`} width={48} />
                    <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => usdM(v)} />
                    <Legend />
                    <Bar dataKey="actual" name="Finance actual" fill={chartColors[0]} radius={[3, 3, 0, 0]} />
                    <Line dataKey="budget" name="Budget" stroke={chartColors[1]} strokeWidth={2} dot={false} />
                    <Line dataKey="projection" name="Projection" stroke={chartColors[3]} strokeWidth={2} strokeDasharray="5 4" dot={false} />
                    <Line dataKey="py" name="Prior year" stroke={chartColors[2]} strokeWidth={1.5} dot={false} />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </Card>
            <Card title="Inventory and planning KPIs" subtitle="Month-end, BU grain (Dec-25 = year start)">
              <div className="h-72">
                <ResponsiveContainer>
                  <LineChart data={d.ops_trend.map((t: R) => ({ ...t, m: monthLabel(t.month), acc: t.forecast_accuracy != null ? t.forecast_accuracy * 100 : null }))}>
                    <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                    <XAxis dataKey="m" /><YAxis yAxisId="d" width={40} /><YAxis yAxisId="p" orientation="right" domain={[60, 100]} width={36} />
                    <Tooltip contentStyle={tooltipStyle} />
                    <Legend />
                    <Line yAxisId="d" dataKey="gross_dii" name="Gross DII (days)" stroke={chartColors[0]} strokeWidth={2} />
                    <Line yAxisId="d" dataKey="net_dii" name="Net DII (days)" stroke={chartColors[1]} strokeWidth={2} />
                    <Line yAxisId="p" dataKey="acc" name="Forecast accuracy %" stroke={chartColors[2]} strokeWidth={2} strokeDasharray="4 3" />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </Card>
          </div>
          <Card title={`Hierarchy drill-down by ${d.by}`} subtitle={`${d.view} ${d.period}`} testId="kpi-breakdown">
            <DataTable rows={d.breakdown} rowKey={(r: R) => r.code} columns={[
              { key: "label", label: "Member", render: (r: R) => <b>{r.label}</b> },
              { key: "sales", label: "Sales", align: "right", render: (r: R) => usdM(r.sales) },
              { key: "budget", label: "Budget", align: "right", render: (r: R) => usdM(r.budget) },
              { key: "var_budget", label: "vs Budget", align: "right", render: (r: R) => <Delta v={r.var_budget} fmt={(x) => usdSigned(x)} /> },
              { key: "var_budget_pct", label: "%", align: "right", render: (r: R) => <Delta v={r.var_budget_pct} fmt={(x) => pct(x, 1, true)} /> },
              { key: "projection", label: "Projection", align: "right", render: (r: R) => usdM(r.projection) },
              { key: "py", label: "Prior year", align: "right", render: (r: R) => usdM(r.py) },
              { key: "yoy_pct", label: "YoY", align: "right", render: (r: R) => <Delta v={r.yoy_pct} fmt={(x) => pct(x, 1, true)} /> },
              { key: "vmc_pct", label: "VMC %", align: "right", render: (r: R) => pct(r.vmc_pct) },
              { key: "cts_pct", label: "CTS %", align: "right", render: (r: R) => pct(r.cts_pct) },
              { key: "backorder", label: "Backorder", align: "right", render: (r: R) => usdM(r.backorder, 2) },
              { key: "backorder_pct", label: "BO % sales", align: "right", render: (r: R) => pct(r.backorder_pct) },
            ]} />
          </Card>
        </div>
      )}</PageState>
    </div>
  );
}
