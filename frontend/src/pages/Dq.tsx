import { BookOpenCheck } from "lucide-react";
import { PageState, SourceBar } from "../components/common";
import { Badge, Card, DataTable, Notice, PageHeader, StatTile, StatusBadge } from "../components/ui";
import { useApi } from "../lib/api";
import { when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function Dq() {
  const q = useApi<R>("/api/dq");
  return (
    <div data-testid="page-dq">
      <PageHeader title="DQ & Reconciliation" icon={<BookOpenCheck size={18} />}
        subtitle="The §10 checks run by every publish: source-to-output, mapping completeness, duplicates, reporting period, financial values, forecast-submission completeness, adjustment, forecast-movement, monthly/quarterly and annual reconciliation, cross-reporting consistency and freshness. A CRITICAL failure blocks publication and keeps the last good data."
        right={<SourceBar source={q.source} note={q.note} />} />
      <PageState q={q}>{(d) => (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile label="Latest run" value={d.latest_run?.publish_run_id ?? "-"} tone={d.latest_run?.status === "SUCCEEDED" ? "good" : "bad"}
              sub={d.latest_run ? `${d.latest_run.reporting_period} · ${d.latest_run.status} · ${when(d.latest_run.finished_at)}` : "no runs"} testId="dq-latest" />
            <StatTile label="Passed" value={d.summary.pass} tone="good" />
            <StatTile label="Warnings" value={d.summary.warn} tone={d.summary.warn ? "warn" : "good"} />
            <StatTile label="Failed" value={d.summary.fail} tone={d.summary.fail ? "bad" : "good"} testId="dq-failed" />
          </div>
          {d.latest_run && d.latest_run.status !== "SUCCEEDED" && d.last_good_run && (
            <Notice tone="warning">The latest run failed; reporting outputs still show run {d.last_good_run.publish_run_id} ({d.last_good_run.reporting_period}), the last successfully validated data.</Notice>
          )}
          <Card title="Checks of the latest run" subtitle={d.latest_run?.message} testId="dq-checks">
            <DataTable rows={d.checks} rowKey={(r: R) => r.check_code} columns={[
              { key: "check_name", label: "Validation", render: (r: R) => <div><b>{r.check_name}</b><div className="font-mono text-[length:var(--text-ui-xs)] text-muted-foreground">{r.check_code}</div></div> },
              { key: "category", label: "Category", render: (r: R) => <Badge>{r.category}</Badge> },
              { key: "severity", label: "Severity", render: (r: R) => <Badge tone={r.severity === "CRITICAL" ? "danger" : "warning"}>{r.severity}</Badge> },
              { key: "status", label: "Result", render: (r: R) => <StatusBadge status={r.status} /> },
              { key: "expected", label: "Expected", align: "right", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.expected}</span> },
              { key: "actual", label: "Actual", align: "right", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.actual}</span> },
              { key: "difference", label: "Difference", align: "right", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.difference ?? "-"}</span> },
              { key: "detail", label: "Detail", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.detail}</span> },
            ]} />
          </Card>
          <Card title="Publish run history" testId="dq-history">
            <DataTable dense rows={d.history} rowKey={(r: R) => r.publish_run_id} columns={[
              { key: "publish_run_id", label: "Run", render: (r: R) => <span className="font-mono">{r.publish_run_id}</span> },
              { key: "submission_id", label: "Submission" },
              { key: "reporting_period", label: "Period" },
              { key: "mode", label: "Mode", render: (r: R) => <Badge>{r.mode}</Badge> },
              { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
              { key: "checks", label: "Pass / warn / fail", align: "right", render: (r: R) => `${r.checks_passed} / ${r.checks_warned} / ${r.checks_failed}` },
              { key: "rows_written", label: "Gold rows", align: "right" },
              { key: "finished_at", label: "Finished", render: (r: R) => when(r.finished_at) },
              { key: "message", label: "Message", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.message}</span> },
            ]} />
          </Card>
        </div>
      )}</PageState>
    </div>
  );
}
