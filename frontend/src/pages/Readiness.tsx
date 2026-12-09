import { motion } from "framer-motion";
import { ArrowRight, CheckCircle2, CircleAlert, Info, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { PageState, SourceBar, StageTracker } from "../components/common";
import { Badge, Card, PageHeader, StatTile, StatusBadge, cx } from "../components/ui";
import { useApi } from "../lib/api";
import { kpiValue, pct, usdM, usdSigned } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function Q({ n, title, link, children }: { n: number; title: string; link: string; children: React.ReactNode }) {
  return (
    <Card testId={`q${n}`} title={<span className="flex items-center gap-2"><span className="grid h-6 w-6 place-items-center rounded-full bg-primary/15 text-[length:var(--text-ui-xs)] font-black text-primary">{n}</span>{title}</span>}
      actions={<Link to={link} className="inline-flex items-center gap-1 text-[length:var(--text-ui-xs)] font-semibold text-primary hover:underline">Details <ArrowRight size={12} /></Link>}>
      {children}
    </Card>
  );
}

export function MiniWaterfall({ steps }: { steps: { label: string; value: number; base: number; end: number; kind: string }[] }) {
  const max = Math.max(...steps.map((s) => s.end));
  const min = Math.min(...steps.map((s) => (s.kind === "total" ? s.end : s.base)));
  const lo = min - (max - min) * 0.6;
  const span = max - lo || 1;
  return (
    <div className="space-y-1.5" data-testid="mini-waterfall">
      {steps.map((s, i) => {
        const a = s.kind === "total" ? lo : s.base;
        const b = s.end;
        return (
          <div key={s.label} className="grid grid-cols-[150px_1fr_86px] items-center gap-2 text-[length:var(--text-ui-xs)]">
            <span className="truncate text-muted-foreground">{s.label}</span>
            <div className="relative h-4 rounded bg-muted/50">
              <motion.div initial={{ width: 0 }} animate={{ width: `${Math.max(0.6, ((b - a) / span) * 100)}%` }} transition={{ delay: i * 0.08, duration: 0.5, ease: "easeOut" }}
                className={cx("absolute inset-y-0 rounded", s.kind === "total" ? "bg-info/70" : s.kind === "decrease" ? "bg-destructive/80" : s.kind === "increase" ? "bg-success/80" : "bg-border")}
                style={{ left: `${((a - lo) / span) * 100}%` }} />
            </div>
            <span className="num text-right font-semibold">{s.kind === "total" ? usdM(s.value) : usdSigned(s.value)}</span>
          </div>
        );
      })}
    </div>
  );
}

export default function Readiness() {
  const q = useApi<R>("/api/readiness");
  return (
    <div data-testid="page-readiness">
      <PageHeader title="Readiness & Performance" icon={<ShieldCheck size={18} />}
        subtitle="The five questions the platform exists to answer, from the latest validated data. Everything here is computed from the published gold tables and the live workflow state."
        right={q.data && <SourceBar source={q.source} note={q.note} period={q.data.published_period} at={q.data.published_at} />} />
      <PageState q={q}>{(d) => {
        const r = d.q1_ready;
        const ready = r.ready;
        return (
          <div className="space-y-4">
            <Q n={1} title="Is the latest financial and operational data complete, accurate and ready for reporting?" link="/monitoring">
              <div className="grid gap-4 lg:grid-cols-[280px_1fr]">
                <motion.div initial={{ scale: 0.96, opacity: 0 }} animate={{ scale: 1, opacity: 1 }} transition={{ type: "spring", stiffness: 260, damping: 26 }}
                  className={cx("rounded-[var(--radius)] border p-4", ready ? "border-success/40 bg-success/10" : "border-destructive/40 bg-destructive/10")} data-testid="readiness-verdict">
                  <div className="flex items-center gap-2 text-[length:var(--text-ui-xl)] font-black">
                    {ready ? <CheckCircle2 className="text-success" /> : <CircleAlert className="text-destructive" />}{r.verdict}
                  </div>
                  <div className="mt-1 text-[length:var(--text-ui-sm)]">Reporting period <b>{r.current_period}</b></div>
                  <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{r.showing}</div>
                  <div className="mt-3 grid grid-cols-2 gap-2 text-[length:var(--text-ui-xs)]">
                    <div><div className="text-muted-foreground">Last published</div><div className="num font-bold">{r.last_published_period}</div></div>
                    <div><div className="text-muted-foreground">Blocking exceptions</div><div className="num font-bold">{r.open_blocking_exceptions}</div></div>
                    <div><div className="text-muted-foreground">Pending mappings</div><div className="num font-bold">{r.pending_mappings}</div></div>
                    <div><div className="text-muted-foreground">Datasets fresh</div><div className="num font-bold">{r.datasets_fresh}/{r.datasets_total}</div></div>
                  </div>
                </motion.div>
                <div className="space-y-3">
                  {r.latest_submission && (
                    <div className="flex flex-wrap items-center gap-2 text-[length:var(--text-ui-sm)]">
                      <span className="text-muted-foreground">Latest pack</span><b>{r.latest_submission.file_name}</b>
                      <StatusBadge status={r.latest_submission.status} /><StageTracker s={r.latest_submission} />
                    </div>
                  )}
                  {r.reasons.length > 0 ? (
                    <ul className="space-y-1.5" data-testid="readiness-reasons">
                      {r.reasons.map((x: string) => <li key={x} className="flex items-start gap-2 text-[length:var(--text-ui-sm)]"><CircleAlert size={14} className="mt-0.5 shrink-0 text-warning" />{x}</li>)}
                    </ul>
                  ) : <div className="text-[length:var(--text-ui-sm)] text-success" data-testid="readiness-green">All checks green: published, reconciled, fresh and certified.</div>}
                  {(r.notes ?? []).length > 0 && (
                    <ul className="space-y-1" data-testid="readiness-notes">
                      {r.notes.map((x: string) => <li key={x} className="flex items-start gap-2 text-[length:var(--text-ui-xs)] text-muted-foreground"><Info size={13} className="mt-0.5 shrink-0 text-info" />{x}</li>)}
                    </ul>
                  )}
                  {r.last_publish_run && <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Last publish run {r.last_publish_run.publish_run_id}: <StatusBadge status={r.last_publish_run.status} /> {r.last_publish_run.message}</div>}
                </div>
              </div>
            </Q>
            <div className="grid gap-4 xl:grid-cols-2">
              <Q n={2} title="How is the business performing against its operational and financial targets?" link="/kpis">
                <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
                  {d.q2_performance.kpis.map((k: R) => (
                    <StatTile key={k.code} label={k.name} tone={k.status} value={kpiValue(k.unit, k.value)}
                      sub={k.code === "SALES" ? `${pct(k.var_budget_pct, 1, true)} vs budget · ${pct(k.yoy_pct, 1, true)} YoY`
                        : k.code === "VMC" ? `${pct(k.pct_of_sales)} of sales (budget ${pct(k.budget_pct_of_sales)})`
                          : k.target != null ? `target ${k.code === "FORECAST_BIAS" ? "±" : ""}${pct(k.target, 0)}` : k.year_start != null ? `year start ${kpiValue(k.unit, k.year_start)}` : k.as_of ? `as of ${k.as_of}` : null} />
                  ))}
                </div>
                <div className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">YTD through {d.q2_performance.period} (validated finance actuals)</div>
              </Q>
              <Q n={3} title="Where are we against our financial commitments?" link="/demand-financial">
                {(() => {
                  const fy = d.q3_commitments.fy;
                  return (
                    <div className="space-y-3">
                      <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                        <StatTile label="Full-year outlook" value={usdM(fy.fy_outlook)} tone="info" sub={`YTD ${usdM(fy.ytd_actual)} + ROY ${usdM(fy.roy_forecast)}`} />
                        <StatTile label="vs Budget" value={usdSigned(fy.dp_vs_budget)} tone={fy.dp_vs_budget >= 0 ? "good" : "bad"} sub={pct(fy.dp_vs_budget_pct, 1, true)} />
                        <StatTile label="vs Projection" value={usdSigned(fy.dp_vs_projection)} tone={fy.dp_vs_projection >= 0 ? "good" : "warn"} sub={pct(fy.dp_vs_projection_pct, 1, true)} />
                        <StatTile label="vs LRFP" value={usdSigned(fy.dp_vs_lrfp)} tone={fy.dp_vs_lrfp >= 0 ? "good" : "bad"} sub={pct(fy.dp_vs_lrfp_pct, 1, true)} />
                      </div>
                      <div className="space-y-1">
                        {d.q3_commitments.by_franchise.map((b: R) => (
                          <div key={b.code} className="flex items-center justify-between gap-2 text-[length:var(--text-ui-sm)]">
                            <span>{b.label}</span>
                            <span className="num">{usdM(b.fy_outlook)} <span className={b.dp_vs_budget >= 0 ? "text-success" : "text-destructive"}>({pct(b.dp_vs_budget_pct, 1, true)} vs budget)</span></span>
                          </div>
                        ))}
                      </div>
                    </div>
                  );
                })()}
              </Q>
              <Q n={4} title="How has the demand forecast changed over time?" link="/plan-evolution">
                <div className="grid grid-cols-3 gap-2">
                  {d.q4_forecast_change.submissions.slice().reverse().map((s: R) => (
                    <StatTile key={s.label} label={`${s.label} · ${s.cycle_month} cycle`} value={usdM(d.q4_forecast_change.fy_by_label[s.label])} tone="info"
                      sub={`actuals to ${s.cutoff_month}`} />
                  ))}
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {d.q4_forecast_change.comparisons.map((c: R) => (
                    <Badge key={c.comparison} tone={c.revenue_change >= 0 ? "success" : "danger"}>{c.comparison}: {usdSigned(c.revenue_change)} ({pct(c.revenue_change_pct, 2, true)})</Badge>
                  ))}
                </div>
              </Q>
              <Q n={5} title="What are the key business drivers contributing to these changes?" link="/plan-evolution">
                <div className="mb-2 flex flex-wrap items-center gap-2 text-[length:var(--text-ui-sm)]">
                  <span className="text-muted-foreground">{d.q5_drivers.comparison}</span>
                  <Badge tone={d.q5_drivers.reconciles ? "success" : "danger"} testId="q5-reconciles">{d.q5_drivers.reconciles ? `Reconciles (residual $${d.q5_drivers.residual.toFixed(2)})` : "Does not reconcile"}</Badge>
                  <span>Main driver: <b>{d.q5_drivers.main_driver}</b></span>
                  {d.q5_drivers.top_bu && <span className="text-muted-foreground">· largest BU movement: {d.q5_drivers.top_bu.label} {usdSigned(d.q5_drivers.top_bu.net_movement)}</span>}
                </div>
                <MiniWaterfall steps={d.q5_drivers.steps} />
              </Q>
            </div>
          </div>
        );
      }}</PageState>
    </div>
  );
}
