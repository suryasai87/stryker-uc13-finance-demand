import { Layers3 } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { HierarchyFilters, PageState, SourceBar, chartColors, tooltipStyle, useFilters } from "../components/common";
import { Badge, Card, DataTable, Delta, Notice, PageHeader, Segmented, StatTile } from "../components/ui";
import { qs, useApi } from "../lib/api";
import { pct, usd, usdM, usdSigned } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function BaseVsNpi({ f }: { f: Record<string, string> }) {
  const q = useApi<R>(`/api/base-npi${qs({ franchise: f.franchise, bu: f.bu })}`);
  return (
    <PageState q={q}>{(d) => (
      <div className="space-y-4">
        <SourceBar source={q.source} note={q.note} period={d.published_period} at={d.published_at} />
        <div className="grid gap-4 xl:grid-cols-[1fr_1.4fr]">
          <Card title="Full-year outlook split: base business, NPI and adjustments" subtitle="By submission">
            <div className="h-72">
              <ResponsiveContainer>
                <BarChart data={d.outlook.slice().reverse()}>
                  <CartesianGrid stroke="hsl(var(--border))" strokeDasharray="3 3" />
                  <XAxis dataKey="label" /><YAxis tickFormatter={(v) => `${(v / 1e6).toFixed(0)}M`} width={56} />
                  <Tooltip contentStyle={tooltipStyle} formatter={(v: any) => usdM(v, 2)} /><Legend />
                  <Bar dataKey="base" name="Base business" stackId="s" fill={chartColors[1]} />
                  <Bar dataKey="npi" name="NPI" stackId="s" fill={chartColors[0]} />
                  <Bar dataKey="adj" name="Adjustments" stackId="s" fill={chartColors[4]} radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
          <Card title="Revisions over equivalent forecast periods (§8.5)" subtitle="Each comparison uses only the months both submissions forecast, so actualization does not distort the split" testId="npi-comparisons">
            <DataTable rows={d.comparisons} rowKey={(r: R) => r.comparison} columns={[
              { key: "comparison", label: "Comparison", render: (r: R) => <div><b>{r.comparison}</b><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">window {r.window}</div></div> },
              { key: "base", label: "Base: from / to", align: "right", render: (r: R) => <span>{usdM(r.base.from)} / {usdM(r.base.to)}</span> },
              { key: "base_rev", label: "Base revision", align: "right", render: (r: R) => <div><Delta v={r.base.revision} fmt={(x) => usdSigned(x, 2)} /><div className="text-[length:var(--text-ui-xs)]">{pct(r.base.revision_pct, 2, true)}</div></div> },
              { key: "npi", label: "NPI: from / to", align: "right", render: (r: R) => <span>{usdM(r.npi.from)} / {usdM(r.npi.to)}</span> },
              { key: "npi_rev", label: "NPI revision", align: "right", render: (r: R) => <div><Delta v={r.npi.revision} fmt={(x) => usdSigned(x, 2)} /><div className="text-[length:var(--text-ui-xs)]">{pct(r.npi.revision_pct, 2, true)}</div></div> },
              { key: "driver", label: "Primary driver", render: (r: R) => <Badge tone={r.driver === "Base business" ? "info" : "primary"}>{r.driver}</Badge> },
            ]} />
            <div className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">The base and NPI revisions equal the decomposition's base and NPI components for the same comparison.</div>
          </Card>
        </div>
        <Card title="L0 full-year outlook by business unit" testId="npi-by-bu">
          <DataTable dense rows={d.by_bu_l0} rowKey={(r: R) => r.bu_code} columns={[
            { key: "label", label: "Business unit", render: (r: R) => <b>{r.label}</b> },
            { key: "base", label: "Base business", align: "right", render: (r: R) => usdM(r.base) },
            { key: "npi", label: "NPI", align: "right", render: (r: R) => usdM(r.npi) },
            { key: "adj", label: "Adjustments", align: "right", render: (r: R) => usdM(r.adj) },
            { key: "share", label: "NPI share", align: "right", render: (r: R) => pct(r.npi / ((r.base || 0) + (r.npi || 0) + (r.adj || 0))) },
          ]} />
        </Card>
      </div>
    )}</PageState>
  );
}

function Adjustments({ f, set }: { f: Record<string, string>; set: (k: string, v: string) => void }) {
  const q = useApi<R>(`/api/adjustments${qs({ submission: f.sub || "L0", quarter: f.quarter || "Q4", region: f.region, country: f.country, franchise: f.franchise, bu: f.bu })}`);
  return (
    <PageState q={q}>{(d) => (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Segmented label="Submission" value={(f.sub || "L0") as "L0"} onChange={(v) => set("sub", v)} testId="adj-sub"
            options={["L0", "L1", "L2"].map((x) => ({ value: x as "L0", label: x }))} />
          <Segmented label="Quarter" value={(f.quarter || "Q4") as "Q4"} onChange={(v) => set("quarter", v)} testId="adj-quarter"
            options={[...d.quarters.map((x: string) => ({ value: x as "Q4", label: x })), { value: "ALL" as "Q4", label: "All forecast months" }]} />
          <SourceBar source={q.source} note={q.note} period={d.published_period} at={d.published_at} />
        </div>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3" data-testid="adj-tiles">
          <StatTile label="Demand plan without adjustments" value={usdM(d.plan_without_adj, 2)} tone="info" testId="adj-without" />
          <StatTile label="Forecast adjustments" value={usdM(d.adjustments, 2)} tone="warn" sub={`${d.records.length} records, ${d.records_without_sku} without SKU retained`} testId="adj-amount" />
          <StatTile label="Demand plan including adjustments" value={usdM(d.plan_with_adj, 2)} tone={d.reconciles ? "good" : "bad"} sub={d.reconciles ? "base + adjustments = adjusted (exact)" : "does not reconcile"} testId="adj-with" />
        </div>
        <Notice>Adjustments stay at their market x franchise x BU reporting context even with no product detail, so they are never dropped by a product join (§8.6).</Notice>
        <div className="grid gap-4 xl:grid-cols-2">
          <Card title="By reporting context" testId="adj-by-context">
            <DataTable dense rows={d.by_context} rowKey={(r: R) => `${r.country_code}-${r.bu_code}`} columns={[
              { key: "country", label: "Market", render: (r: R) => <b>{r.country}</b> },
              { key: "franchise", label: "Franchise" },
              { key: "business_unit", label: "BU" },
              { key: "plan_without_adj", label: "Without", align: "right", render: (r: R) => usdM(r.plan_without_adj, 2) },
              { key: "adjustments", label: "Adjustments", align: "right", render: (r: R) => usdM(r.adjustments, 2) },
              { key: "plan_with_adj", label: "With", align: "right", render: (r: R) => usdM(r.plan_with_adj, 2) },
            ]} />
          </Card>
          <Card title="Adjustment records" subtitle={`Submission ${d.submission_id}`} testId="adj-records">
            <DataTable dense rows={d.records} rowKey={(r: R) => r.adjustment_id} columns={[
              { key: "month", label: "Month" },
              { key: "country", label: "Market" },
              { key: "business_unit", label: "BU" },
              { key: "sku", label: "SKU", render: (r: R) => r.sku ?? <Badge>none</Badge> },
              { key: "amount", label: "Amount", align: "right", render: (r: R) => usd(r.amount) },
              { key: "reason", label: "Reason", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.reason}</span> },
            ]} />
          </Card>
        </div>
      </div>
    )}</PageState>
  );
}

export default function BaseNpi() {
  const [f, set] = useFilters(["tab", "sub", "quarter", "region", "country", "franchise", "bu"], { tab: "npi" });
  return (
    <div data-testid="page-base-npi">
      <PageHeader title="Base vs NPI & Adjustments" icon={<Layers3 size={18} />}
        subtitle="Is forecast growth or decline driven by the existing business or by new product introductions (§8.5)? And what does the plan look like with and without business-driven adjustments (§8.6)?" />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Segmented label="View" value={(f.tab || "npi") as "npi"} onChange={(v) => set("tab", v)} testId="npi-tab"
          options={[{ value: "npi" as const, label: "Base vs NPI" }, { value: "adj" as "npi", label: "Forecast adjustments" }]} />
        <HierarchyFilters f={f} set={set} geo={f.tab === "adj"} />
      </div>
      {f.tab === "adj" ? <Adjustments f={f} set={set} /> : <BaseVsNpi f={f} />}
    </div>
  );
}
