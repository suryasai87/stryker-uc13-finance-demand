import { Download, ListChecks, RefreshCw } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { PageState, SourceBar, StageTracker } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, Field, Modal, Notice, PageHeader, Segmented, SeverityBadge, StatusBadge, inputCls, useToast } from "../components/ui";
import { post, useApi } from "../lib/api";
import { when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function Exceptions() {
  const [sp, setSp] = useSearchParams();
  const me = useMe();
  const toast = useToast();
  const all = useApi<R>("/api/exceptions");
  const subs: R[] = all.data?.submissions ?? [];
  const sid = sp.get("submission") || subs.find((s) => s.blocking_issues > 0 && s.status === "VALIDATION_FAILED")?.submission_id || subs[0]?.submission_id || "";
  const detail = useApi<R>(sid ? `/api/submissions/${sid}` : null);
  const [show, setShow] = useState<"open" | "all">("open");
  const [waive, setWaive] = useState<R | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const issues: R[] = useMemo(() => (detail.data?.issues ?? []).filter((i: R) => show === "all" || i.status === "OPEN"), [detail.data, show]);

  const revalidate = async () => {
    setBusy(true);
    try {
      const r = await post<R>(`/api/submissions/${sid}/revalidate`, {});
      toast(`Re-validated: ${r.data.submission.status.replace(/_/g, " ").toLowerCase()}, ${r.data.submission.blocking_issues} blocking`, r.data.submission.blocking_issues ? "error" : "success");
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  const doWaive = async () => {
    try {
      await post(`/api/exceptions/${waive.issue_id}/waive`, { reason });
      toast("Issue waived with reason");
      setWaive(null); setReason("");
    } catch (e) { toast((e as Error).message, "error"); }
  };

  return (
    <div data-testid="page-exceptions">
      <PageHeader title="Validation & Exceptions" icon={<ListChecks size={18} />}
        subtitle="The exception report sent to Finance (§5.5): affected worksheet, column or measure, expected vs received, severity and the recommended corrective action. Blocking issues stop publication."
        right={<SourceBar source={all.source} note={all.note} />} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <label className="inline-flex items-center gap-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground">
          Submission
          <select name="submission" data-testid="exc-submission" value={sid} onChange={(e) => setSp({ submission: e.target.value })}
            className="rounded-md border border-border bg-card px-2 py-1 text-[length:var(--text-ui-sm)] text-foreground">
            {subs.map((s) => <option key={s.submission_id} value={s.submission_id}>{s.submission_id} · {s.file_name} · {s.status}</option>)}
          </select>
        </label>
        <Segmented label="Show" value={show} onChange={setShow} options={[{ value: "open", label: "Open" }, { value: "all", label: "All" }]} testId="exc-show" />
        {sid && <a href={`/api/submissions/${sid}/exception-report.csv`} className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-[length:var(--text-ui-xs)] font-semibold hover:bg-muted"><Download size={12} /> Exception report (CSV)</a>}
        {sid && can(me, "revalidate") && ["VALIDATION_FAILED", "VALIDATED", "PUBLISH_FAILED"].includes(detail.data?.submission?.status) && (
          <Button size="sm" icon={<RefreshCw size={12} />} busy={busy} onClick={revalidate} testId="revalidate">Re-validate with current mappings</Button>
        )}
      </div>
      <PageState q={detail}>{(d) => {
        const s = d.submission;
        const blocking = d.issues.filter((i: R) => i.status === "OPEN" && i.blocking).length;
        return (
          <div className="space-y-4">
            <Card title={`${s.file_name}`} subtitle={`Reporting period ${s.reporting_period} · version ${s.version} · submitted ${when(s.submitted_at)} by ${s.submitted_by}`}
              actions={<><StatusBadge status={s.status} testId="exc-status" /><StageTracker s={s} /></>}>
              {blocking > 0 ? (
                <Notice tone="warning"><b>{blocking} blocking issue(s)</b> prevent publication. Finance corrects the workbook and resubmits; genuine terminology changes wait for the{" "}
                  <Link to="/mappings" className="font-semibold text-primary hover:underline">mapping owner</Link>.</Notice>
              ) : <Notice tone="success">No open blocking issues: {s.status === "PUBLISHED" ? "published to reporting." : s.status === "SUPERSEDED" ? `superseded by ${s.superseded_by}.` : "eligible for publishing."}</Notice>}
            </Card>
            <Card title="Exception report" subtitle={`${issues.length} ${show === "open" ? "open" : ""} finding(s)`} testId="exception-report">
              <DataTable testId="issues-table" rows={issues} rowKey={(r: R) => String(r.issue_id)} columns={[
                { key: "worksheet", label: "Worksheet", render: (r: R) => <b>{r.worksheet ?? "(file)"}</b> },
                { key: "issue_type", label: "Issue identified", render: (r: R) => <div><div className="font-semibold">{r.issue_type}</div><div className="max-w-md text-[length:var(--text-ui-xs)] text-muted-foreground">{r.description}</div></div> },
                { key: "column_name", label: "Column / measure", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.column_name ?? "-"}{r.cell_refs ? ` · ${r.cell_refs}` : ""}</span> },
                { key: "expected", label: "Expected", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.expected}</span> },
                { key: "received", label: "Received", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)] text-warning">{r.received}</span> },
                { key: "severity", label: "Severity", render: (r: R) => <SeverityBadge severity={r.severity} /> },
                { key: "recommended_action", label: "Recommended action", render: (r: R) => (
                  <div className="max-w-sm text-[length:var(--text-ui-xs)]">{r.recommended_action}
                    {r.mapping_id && <div><Link to="/mappings" className="font-semibold text-primary hover:underline">Mapping proposal #{r.mapping_id}</Link></div>}
                  </div>) },
                { key: "status", label: "Status", render: (r: R) => (
                  <div className="space-y-1"><StatusBadge status={r.status} />
                    {r.status === "OPEN" && !r.blocking && can(me, "waive_issue") && <div><Button size="sm" variant="ghost" onClick={() => setWaive(r)}>Waive</Button></div>}
                    {r.resolution_note && <div className="max-w-[180px] text-[length:var(--text-ui-xs)] text-muted-foreground">{r.resolution_note}</div>}
                  </div>) },
              ]} />
            </Card>
            <Card title="Validation checks (§5.3 + §5.4)" subtitle="Every check for this submission's latest validation" testId="checks-grid">
              <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-4">
                {d.checks.map((c: R) => (
                  <div key={c.check_code} data-testid={`check-${c.check_code}`} className="rounded-md border border-border p-2.5">
                    <div className="flex items-center justify-between gap-2"><span className="text-[length:var(--text-ui-sm)] font-semibold">{c.check_name}</span><StatusBadge status={c.status} /></div>
                    <div className="mt-1 text-[length:var(--text-ui-xs)] text-muted-foreground">{c.requirement}</div>
                    <div className="mt-1 text-[length:var(--text-ui-xs)]">{c.detail}{c.issue_count ? <Badge>{c.issue_count}</Badge> : null}</div>
                  </div>
                ))}
              </div>
            </Card>
          </div>
        );
      }}</PageState>
      <Modal open={!!waive} title="Waive a non-blocking issue" onClose={() => setWaive(null)} testId="waive-modal">
        <p className="mb-3 text-[length:var(--text-ui-sm)] text-muted-foreground">{waive?.issue_type} on {waive?.worksheet}: {waive?.description}</p>
        <Field label="Reason (recorded in the audit log)"><textarea className={inputCls} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <div className="mt-3 flex justify-end gap-2"><Button onClick={() => setWaive(null)}>Cancel</Button><Button variant="primary" disabled={!reason.trim()} onClick={doWaive}>Waive</Button></div>
      </Modal>
    </div>
  );
}
