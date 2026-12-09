import { motion } from "framer-motion";
import {
  BadgeCheck, Bell, Boxes, Cog, Database, ExternalLink, FileSpreadsheet, FileWarning, GitCompareArrows, LayoutDashboard, Layers, ShieldCheck, Sparkles, Users, Workflow,
} from "lucide-react";
import FlowDiagram, { type FlowEdge, type FlowNode } from "../components/FlowDiagram";
import { Card, PageHeader, SourcePill } from "../components/ui";
import { useApi } from "../lib/api";

const P = "hsl(var(--primary))";
const T = "hsl(var(--db-teal))";
const O = "hsl(var(--chart-5))";
const B = "hsl(var(--chart-2))";
const IC = { size: 15 };

const NODES: FlowNode[] = [
  { id: "upload", x: 20, y: 20, step: 1, title: "Finance pack upload", subtitle: "Actuals · Budget · Projection", icon: <FileSpreadsheet {...IC} />, accent: P },
  { id: "cleanse", x: 270, y: 20, step: 2, title: "Values-only cleansing", subtitle: "Office Script, automated", icon: <Sparkles {...IC} />, accent: P },
  { id: "validate", x: 520, y: 20, step: 3, title: "Validate + map", subtitle: "12 checks · §5.4 mappings", icon: <ShieldCheck {...IC} />, accent: P },
  { id: "exceptions", x: 770, y: 20, step: 4, title: "Exception feedback", subtitle: "expected vs received", icon: <FileWarning {...IC} />, accent: O },
  { id: "approve", x: 1020, y: 20, step: 5, title: "Owner approves", subtitle: "approve · override · reject", icon: <GitCompareArrows {...IC} />, accent: O },
  { id: "sources", x: 20, y: 225, title: "ERP · IBP · Anaplan · MDG", subtitle: "sales · plans · inventory", icon: <Boxes {...IC} />, accent: B },
  { id: "job", x: 270, y: 225, step: 6, title: "Publish job", subtitle: "serverless · idempotent", icon: <Cog {...IC} />, accent: B },
  { id: "bronze", x: 520, y: 225, title: "Bronze", subtitle: "as landed, source naming", icon: <Layers {...IC} />, accent: B },
  { id: "silver", x: 770, y: 225, title: "Silver", subtitle: "approved mappings applied", icon: <Layers {...IC} />, accent: B },
  { id: "gold", x: 1020, y: 225, step: 7, title: "Gold + §10 checks", subtitle: "written only if all pass", icon: <BadgeCheck {...IC} />, accent: B },
  { id: "lakebase", x: 270, y: 430, title: "Lakebase", subtitle: "submissions · issues · mappings", icon: <Database {...IC} />, accent: T },
  { id: "pages", x: 520, y: 430, step: 8, title: "Analytics pages", subtitle: "KPI · demand · drivers", icon: <LayoutDashboard {...IC} />, accent: T },
  { id: "outbox", x: 770, y: 430, title: "Notification outbox", subtitle: "email · Teams · in-app", icon: <Bell {...IC} />, accent: T },
  { id: "users", x: 1020, y: 430, step: 9, title: "Finance · Planning · Reporting", subtitle: "exception-based operating", icon: <Users {...IC} />, accent: T },
];

const EDGES: FlowEdge[] = [
  { from: "upload", to: "cleanse", color: P, dots: 2 },
  { from: "cleanse", to: "validate", color: P, dots: 2 },
  { from: "validate", to: "exceptions", color: O, dots: 2 },
  { from: "exceptions", to: "approve", color: O, dots: 2 },
  { from: "validate", to: "job", fromSide: "bottom", toSide: "top", color: P, dots: 3, label: "passes" },
  { from: "sources", to: "job", color: B, dots: 2 },
  { from: "job", to: "bronze", color: B, dots: 2 },
  { from: "bronze", to: "silver", color: B, dots: 2 },
  { from: "silver", to: "gold", color: B, dots: 2 },
  { from: "lakebase", to: "job", fromSide: "top", toSide: "bottom", color: T, dots: 2, label: "manifest" },
  { from: "gold", to: "pages", fromSide: "bottom", toSide: "top", color: T, dots: 3, label: "last good data" },
  { from: "lakebase", to: "pages", color: T, dots: 2 },
  { from: "pages", to: "outbox", color: T, dots: 2 },
  { from: "outbox", to: "users", color: T, dots: 2 },
];

const STEPS: [string, string, string][] = [
  ["1-2", "Submit & cleanse", "Finance uploads the monthly pack in one place. The original is retained in a UC volume and a values-only copy is produced: every worksheet is replaced by its evaluated values, names and structure preserved, error values flagged, numeric totals proven unchanged."],
  ["3-5", "Validate, feed back, approve", "Twelve §5.3 structure and format checks plus §5.4 mapping validation against the central repository. Issues go back to the submitter with expected vs received, severity and corrective action; new or renamed terms are routed to the mapping owner."],
  ["6-7", "Publish with guard rails", "A serverless job lands the pack, conforms every dataset through the approved mappings, builds gold with the §9 calculations and runs fifteen §10 checks. Gold is written only if no critical check fails, so reports keep their last good data."],
  ["8-9", "Analyse & act", "KPIs, demand vs financial, quarterly phasing, L0/L1/L2 evolution, a waterfall that reconciles to the cent, Base vs NPI and adjustments. The home page answers the five business questions; stakeholders are notified on completion."],
];

interface Res { groups: { title: string; items: { label: string; value: string; url: string | null }[] }[]; note: string }

function WhereItRuns() {
  const r = useApi<Res>("/api/platform/resources");
  if (!r.data || r.data.groups.length === 0) return null;
  return (
    <Card title="Where it runs" subtitle={r.data.note} actions={<SourcePill source={r.source} />} testId="where-it-runs">
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-5">
        {r.data.groups.map((g) => (
          <div key={g.title} className="rounded-md border border-border p-3">
            <div className="mb-2 text-[length:var(--text-ui-xs)] font-semibold uppercase tracking-wide text-muted-foreground">{g.title}</div>
            <ul className="space-y-1.5">
              {g.items.map((i) => (
                <li key={i.label} className="text-[length:var(--text-ui-sm)]">
                  <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{i.label}</div>
                  {i.url ? (
                    <a href={i.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 break-all font-mono text-primary hover:underline">
                      {i.value}<ExternalLink size={11} aria-hidden />
                    </a>
                  ) : <span className="break-all font-mono">{i.value}</span>}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

export default function HowItWorks() {
  return (
    <div className="space-y-5" data-testid="page-how-it-works">
      <PageHeader title="How It Works" icon={<Workflow size={18} />}
        subtitle="From a monthly finance workbook and the operational sources to validated, reconciled financial, operational and demand-planning analytics, with every exception routed to its owner." />
      <Card className="!p-4"><FlowDiagram nodes={NODES} edges={EDGES} width={1230} height={540} /></Card>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {STEPS.map(([n, t, d], i) => (
          <motion.div key={n} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 + i * 0.06, duration: 0.4 }}
            className="rounded-[var(--radius)] border border-border bg-card p-4">
            <div className="font-mono text-[length:var(--text-ui-xs)] text-primary">{n}</div>
            <div className="text-[length:var(--text-ui-md)] font-bold">{t}</div>
            <div className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">{d}</div>
          </motion.div>
        ))}
      </div>
      <WhereItRuns />
    </div>
  );
}
