import { BadgeCheck, Network } from "lucide-react";
import { Link } from "react-router-dom";
import { PageState, SourceBar, StageTracker } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, PageHeader, SeverityBadge, StatTile, StatusBadge, useToast } from "../components/ui";
import { post, useApi } from "../lib/api";
import { when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function Monitoring() {
  const q = useApi<R>("/api/monitoring");
  const me = useMe();
  const toast = useToast();
  const certifyMine = async (period: string) => {
    try {
      const r = await post<R[]>("/api/datasets/certify-owned", { period });
      toast(`Certified ${r.data.length} dataset(s) for ${period}`);
    } catch (e) { toast((e as Error).message, "error"); }
  };
  return (
    <div data-testid="page-monitoring">
      <PageHeader title="Monitoring & Audit" icon={<Network size={18} />}
        subtitle="One view of the processing lifecycle (§12): latest files, period and version, stage statuses, DQ results, outstanding exceptions, processing status, readiness, last published period and the full history."
        right={<SourceBar source={q.source} note={q.note} />} />
      <PageState q={q}>{(d) => (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <StatTile label="Last published period" value={d.last_published_period ?? "-"} tone="good" testId="mon-last-published" />
            <StatTile label="Current period" value={d.current_period} tone="info" />
            <StatTile label="Submissions" value={d.counts.submissions} sub={`${d.counts.published} published`} />
            <StatTile label="Open exceptions" value={d.counts.open_exceptions} tone={d.counts.blocking ? "bad" : "good"} sub={`${d.counts.blocking} blocking`} />
            <StatTile label="Latest DQ" value={d.dq_latest?.run ? `${d.dq_latest.pass}/${d.dq_latest.pass + d.dq_latest.warn + d.dq_latest.fail}` : "-"}
              tone={d.dq_latest?.fail ? "bad" : "good"} sub={d.dq_latest?.run ? `run ${d.dq_latest.run.publish_run_id}` : ""} />
          </div>
          <Card title="Latest source files received" testId="mon-files">
            <DataTable rows={d.submissions} rowKey={(r: R) => r.submission_id} columns={[
              { key: "submission_id", label: "Submission", render: (r: R) => <Link className="font-mono font-semibold text-primary hover:underline" to={`/exceptions?submission=${r.submission_id}`}>{r.submission_id}</Link> },
              { key: "reporting_period", label: "Period" },
              { key: "version", label: "Version", align: "right" },
              { key: "file_name", label: "File", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.file_name}</span> },
              { key: "submitted_at", label: "Received", render: (r: R) => when(r.submitted_at) },
              { key: "stages", label: "Cleanse · Format · Mapping · DQ · Publish", render: (r: R) => <StageTracker s={r} /> },
              { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
            ]} />
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Outstanding business exceptions" testId="mon-exceptions">
              <DataTable dense rows={d.open_exceptions.slice(0, 25)} rowKey={(r: R) => String(r.issue_id)} empty="No open exceptions" columns={[
                { key: "submission_id", label: "Submission", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.submission_id}</span> },
                { key: "worksheet", label: "Worksheet" },
                { key: "issue_type", label: "Issue" },
                { key: "severity", label: "Severity", render: (r: R) => <SeverityBadge severity={r.severity} /> },
                { key: "age", label: "Raised", render: (r: R) => when(r.created_at) },
              ]} />
            </Card>
            <Card title="Data processing runs" subtitle="App-triggered runs (Lakebase) reconciled with the job's ops_publish_runs in Unity Catalog" testId="mon-runs">
              <DataTable dense rows={d.publish_runs} rowKey={(r: R) => r.run_id} empty="No runs yet" columns={[
                { key: "run_id", label: "Run", render: (r: R) => r.run_page_url ? <a className="font-mono text-primary hover:underline" target="_blank" rel="noreferrer" href={r.run_page_url}>{r.run_id}</a> : <span className="font-mono">{r.run_id}</span> },
                { key: "submission_id", label: "Submission" },
                { key: "mode", label: "Mode", render: (r: R) => <Badge>{r.mode}</Badge> },
                { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
                { key: "triggered_at", label: "Triggered", render: (r: R) => when(r.triggered_at) },
                { key: "dq", label: "DQ", render: (r: R) => r.checks_passed != null ? `${r.checks_passed} pass / ${r.checks_failed} fail` : "-" },
              ]} />
            </Card>
          </div>
          <Card title="Source datasets: freshness and owner certification" subtitle="§4 datasets with their owners; readiness needs fresh data and owner certification for the period"
            actions={can(me, "certify_dataset") && <Button size="sm" icon={<BadgeCheck size={12} />} onClick={() => certifyMine(d.current_period)} testId="certify-mine">Certify my datasets for {d.current_period}</Button>}
            testId="mon-datasets">
            <DataTable dense rows={d.datasets} rowKey={(r: R) => r.dataset_id} columns={[
              { key: "name", label: "Dataset", render: (r: R) => <div><b>{r.name}</b><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{r.description}</div></div> },
              { key: "owner_role", label: "Owner", render: (r: R) => <Badge>{r.owner_role.replace(/_/g, " ").toLowerCase()}</Badge> },
              { key: "source_system", label: "Source" },
              { key: "frequency", label: "Frequency" },
              { key: "uc_table", label: "Table", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.uc_table}</span> },
              { key: "latest_period", label: "Latest", render: (r: R) => <span className="font-mono">{r.latest_period ?? "-"}</span> },
              { key: "row_count", label: "Rows", align: "right" },
              { key: "fresh", label: "Fresh", render: (r: R) => <StatusBadge status={r.fresh ? "PASS" : "FAIL"} /> },
              { key: "certified", label: "Certified", render: (r: R) => r.needs_certification ? <span><StatusBadge status={r.certified ? "PASS" : "PENDING"} /> <span className="text-[length:var(--text-ui-xs)] text-muted-foreground">{r.certified_period ?? ""}</span></span> : <span className="text-muted-foreground">n/a</span> },
            ]} />
          </Card>
          <Card title="Processing history" subtitle="Latest stage events across all submissions" testId="mon-events">
            <DataTable dense rows={d.events} rowKey={(r: R) => String(r.event_id)} columns={[
              { key: "at", label: "When", render: (r: R) => when(r.at) },
              { key: "submission_id", label: "Submission", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.submission_id}</span> },
              { key: "stage", label: "Stage", render: (r: R) => <b>{r.stage}</b> },
              { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
              { key: "actor", label: "Actor", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.actor}</span> },
              { key: "detail", label: "Detail", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.detail}</span> },
            ]} />
          </Card>
        </div>
      )}</PageState>
    </div>
  );
}
