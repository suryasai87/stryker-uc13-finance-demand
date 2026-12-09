import { Download, FileSpreadsheet, RefreshCw, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { PageState, SourceBar, StageTracker, useOptions } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, Field, Notice, PageHeader, StatusBadge, inputCls, useToast } from "../components/ui";
import { post, upload, useApi } from "../lib/api";
import { num, when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function Detail({ sid }: { sid: string }) {
  const q = useApi<R>(`/api/submissions/${sid}`);
  const toast = useToast();
  const me = useMe();
  const status = q.data?.submission?.status;
  useEffect(() => {
    if (status !== "PUBLISHING") return undefined;
    const t = setInterval(() => { post("/api/reconcile", {}).catch(() => undefined); }, 10000);
    return () => clearInterval(t);
  }, [status]);
  return (
    <PageState q={q}>{(d) => {
      const s = d.submission;
      const sheets = s.cleansing_report?.sheets ?? [];
      return (
        <div className="space-y-4" data-testid="submission-detail">
          <Card title={`${s.submission_id} · ${s.file_name}`} subtitle={`${s.reporting_period} · version ${s.version} · ${s.category}`}
            actions={<>
              <StatusBadge status={s.status} testId="detail-status" />
              <a className="text-[length:var(--text-ui-xs)] font-semibold text-primary hover:underline" href={`/api/submissions/${s.submission_id}/file?kind=original`}>Original</a>
              {s.cleansed_path && <a className="text-[length:var(--text-ui-xs)] font-semibold text-primary hover:underline" href={`/api/submissions/${s.submission_id}/file?kind=cleansed`}>Values-only copy</a>}
              <Link className="text-[length:var(--text-ui-xs)] font-semibold text-primary hover:underline" to={`/exceptions?submission=${s.submission_id}`}>Exception report</Link>
              {s.status === "PUBLISH_FAILED" && can(me, "publish") && (
                <Button size="sm" icon={<RefreshCw size={12} />} onClick={() => post(`/api/submissions/${s.submission_id}/publish`, {}).then(() => toast("Publish retried")).catch((e) => toast(e.message, "error"))}>Retry publish</Button>
              )}
            </>}>
            <div className="grid gap-3 md:grid-cols-[1fr_auto]">
              <div className="grid grid-cols-2 gap-2 text-[length:var(--text-ui-sm)] md:grid-cols-4">
                <div><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Submitted by</div>{s.submitted_by}</div>
                <div><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Submitted at</div>{when(s.submitted_at)}</div>
                <div><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Blocking / total issues</div><span className="num">{s.blocking_issues} / {s.total_issues}</span></div>
                <div><div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Checksum</div><span className="font-mono text-[length:var(--text-ui-xs)]">{s.checksum?.slice(0, 16)}...</span></div>
              </div>
              <StageTracker s={s} />
            </div>
            {s.status === "PUBLISHING" && <div className="mt-3"><Notice>The publish job is running (run {s.job_run_id}). This page checks for completion every 10 seconds.</Notice></div>}
          </Card>
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Values-only cleansing (§5.2)" subtitle="Replaces the manual Office Script: every worksheet rebuilt from evaluated values, original names kept, totals proven unchanged">
              <DataTable dense testId="cleansing-table" rows={sheets} columns={[
                { key: "worksheet", label: "Worksheet" },
                { key: "rows_kept", label: "Rows", align: "right" },
                { key: "formula_cells", label: "Formulas", align: "right" },
                { key: "formula_errors", label: "Errors", align: "right", render: (r: R) => <span className={r.formula_errors ? "font-bold text-destructive" : ""}>{r.formula_errors}</span> },
                { key: "missing_cached_values", label: "No cached", align: "right" },
                { key: "blank_rows_removed", label: "Blank rows", align: "right" },
                { key: "values_preserved", label: "Totals preserved", align: "center", render: (r: R) => <Badge tone={r.values_preserved ? "success" : "danger"}>{r.values_preserved ? "yes" : "NO"}</Badge> },
              ]} />
              {(s.cleansing_report?.steps ?? []).length > 0 && (
                <details className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">
                  <summary className="cursor-pointer font-semibold">Office Script steps performed</summary>
                  <ol className="mt-1 list-decimal space-y-0.5 pl-5">{s.cleansing_report.steps.map((x: string) => <li key={x}>{x}</li>)}</ol>
                </details>
              )}
            </Card>
            <Card title="Processing record" subtitle="Every stage transition, from upload to publication">
              <ol className="relative space-y-2 border-l border-border pl-4" data-testid="event-timeline">
                {d.events.map((e: R) => (
                  <li key={e.event_id} className="text-[length:var(--text-ui-sm)]">
                    <span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full bg-primary" />
                    <div className="flex flex-wrap items-center gap-2"><b>{e.stage}</b><StatusBadge status={e.status} /><span className="text-[length:var(--text-ui-xs)] text-muted-foreground">{when(e.at)} · {e.actor}</span></div>
                    <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{e.detail}</div>
                  </li>
                ))}
              </ol>
            </Card>
          </div>
        </div>
      );
    }}</PageState>
  );
}

export default function Submit() {
  const me = useMe();
  const opts = useOptions();
  const toast = useToast();
  const subs = useApi<R[]>("/api/submissions");
  const samples = useApi<R[]>("/api/samples");
  const [period, setPeriod] = useState("");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [result, setResult] = useState<R | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const per = period || opts?.demo_period || "2026-09";
  const allowed = can(me, "submit");
  useEffect(() => { if (!selected && subs.data?.length) setSelected(subs.data[0].submission_id); }, [subs.data, selected]);
  const periods = useMemo(() => (opts?.periods ?? []).map((p) => ({ value: p, label: p })), [opts]);

  const submit = async () => {
    if (!file) return;
    setBusy(true);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("period", per);
    fd.append("notes", notes);
    try {
      const r = await upload<R>("/api/submissions", fd);
      setResult(r.data);
      setSelected(r.data.submission.submission_id);
      toast(`${r.data.submission.submission_id}: ${r.data.submission.status.replace(/_/g, " ").toLowerCase()} (${r.data.submission.blocking_issues} blocking issues)`,
        r.data.submission.blocking_issues ? "error" : "success");
      setFile(null);
      if (fileRef.current) fileRef.current.value = "";
    } catch (e) {
      toast((e as Error).message, "error");
    } finally { setBusy(false); }
  };

  return (
    <div data-testid="page-submit">
      <PageHeader title="Submit & Track" icon={<FileSpreadsheet size={18} />}
        subtitle="One central place for Finance to submit the monthly workbook (§5.1). Cleansing and validation start automatically; the original is retained for audit."
        right={<SourceBar source={subs.source} note={subs.note} />} />
      <div className="mb-4 grid gap-4 xl:grid-cols-[1.1fr_1fr_1fr]">
        <Card title="Upload a finance pack" subtitle={allowed ? "Accepted: .xlsx / .xlsm, template FIN-PACK v3" : "Your role cannot submit: switch to Finance submitter (admins: View as)"} testId="upload-card">
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <Field label="Reporting month">
                <select name="period" data-testid="upload-period" className={inputCls} value={per} onChange={(e) => setPeriod(e.target.value)}>
                  {periods.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
                </select>
              </Field>
              <Field label="Category / scope">
                <div className="rounded-md border border-border bg-muted px-2.5 py-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground">Actuals · Budget · Projection | AMER + EMEA</div>
              </Field>
            </div>
            <Field label="Workbook">
              <input ref={fileRef} type="file" name="file" accept=".xlsx,.xlsm,.xls,.csv" data-testid="upload-file" disabled={!allowed}
                onChange={(e) => setFile(e.target.files?.[0] ?? null)} className={inputCls} />
            </Field>
            <Field label="Notes (optional)">
              <input name="notes" value={notes} onChange={(e) => setNotes(e.target.value)} className={inputCls} placeholder="e.g. corrected Budget!G5 reference" />
            </Field>
            <Button variant="primary" icon={<Upload size={14} />} busy={busy} disabled={!file || !allowed} onClick={submit} testId="upload-submit">Submit for validation</Button>
            {result && (
              <Notice tone={result.submission.blocking_issues ? "warning" : "success"}>
                <b>{result.submission.submission_id}</b> is <b>{result.submission.status.replace(/_/g, " ").toLowerCase()}</b>:
                {" "}{result.submission.blocking_issues} blocking of {result.submission.total_issues} findings.{" "}
                <Link className="font-semibold text-primary hover:underline" to={`/exceptions?submission=${result.submission.submission_id}`}>Open the exception report</Link>
              </Notice>
            )}
          </div>
        </Card>
        <Card title="Sample workbooks" subtitle="Realistic packs with formulas and cached values, as saved by Excel">
          <ul className="space-y-2" data-testid="samples">
            {(samples.data ?? []).map((s: R) => (
              <li key={s.name} className="flex items-start justify-between gap-2 rounded-md border border-border p-2">
                <div className="min-w-0">
                  <div className="truncate font-mono text-[length:var(--text-ui-xs)] font-semibold">{s.name}</div>
                  <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">{s.description}</div>
                </div>
                <a href={`/api/samples/${s.name}`} download className="shrink-0 rounded-md border border-border p-1.5 hover:bg-muted" aria-label={`Download ${s.name}`}><Download size={14} /></a>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Template requirements (§5.3)" subtitle="What the validator expects">
          <div className="space-y-2 text-[length:var(--text-ui-xs)]">
            {(opts?.template ?? []).map((t) => (
              <div key={t.worksheet} className="rounded-md border border-border p-2">
                <div className="flex items-center gap-2 font-semibold">{t.worksheet}<Badge tone={t.mandatory ? "primary" : "neutral"}>{t.mandatory ? "mandatory" : "optional"}</Badge><Badge>{t.classification}</Badge></div>
                {t.required_columns.length > 0 && <div className="mt-1 text-muted-foreground">Required: {t.required_columns.join(", ")}</div>}
                {t.period_rule !== "-" && <div className="text-muted-foreground">{t.period_rule}</div>}
              </div>
            ))}
          </div>
        </Card>
      </div>
      <Card title="Submissions" subtitle="Latest first: reporting period, version, status and stage-by-stage processing" testId="submissions-card">
        <PageState q={subs}>{(rows) => (
          <DataTable testId="submissions-table" rows={rows} rowKey={(r: R) => r.submission_id} onRow={(r: R) => setSelected(r.submission_id)}
            highlight={(r: R) => r.submission_id === selected} columns={[
              { key: "submission_id", label: "Submission", render: (r: R) => <span className="font-mono font-semibold">{r.submission_id}</span> },
              { key: "reporting_period", label: "Period" },
              { key: "version", label: "Ver", align: "right" },
              { key: "file_name", label: "File", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.file_name}</span> },
              { key: "submitted_by", label: "Submitted by", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.submitted_by}</span> },
              { key: "submitted_at", label: "At", render: (r: R) => when(r.submitted_at) },
              { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
              { key: "stages", label: "Stages", render: (r: R) => <StageTracker s={r} /> },
              { key: "blocking_issues", label: "Blocking", align: "right", render: (r: R) => num(r.blocking_issues) },
            ]} />
        )}</PageState>
      </Card>
      {selected && <div className="mt-4"><Detail key={selected} sid={selected} /></div>}
    </div>
  );
}
