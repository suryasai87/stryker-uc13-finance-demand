import { Check, GitCompareArrows, Plus, X } from "lucide-react";
import { useMemo, useState } from "react";
import { PageState, SourceBar, useOptions } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, Field, Modal, Notice, PageHeader, Select, StatusBadge, inputCls, useToast } from "../components/ui";
import { post, qs, useApi } from "../lib/api";
import { pct, when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

function Decide({ p, onDone }: { p: R; onDone: () => void }) {
  const toast = useToast();
  const [mode, setMode] = useState<"APPROVE" | "OVERRIDE" | "REJECT" | null>(null);
  const [reason, setReason] = useState("");
  const [code, setCode] = useState(p.canonical_code ?? p.canonical_options?.[0]?.code ?? "");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await post(`/api/mappings/${p.mapping_id}/decision`, { decision: mode, reason, canonical_code: mode === "OVERRIDE" ? code : undefined, expected_version: p.version });
      toast(`Mapping ${mode === "REJECT" ? "rejected" : "approved"}: ${p.source_value}`);
      setMode(null); onDone();
    } catch (e) { toast((e as Error).message, "error"); } finally { setBusy(false); }
  };
  return (
    <>
      <div className="flex flex-wrap gap-1.5">
        <Button size="sm" variant="primary" icon={<Check size={12} />} onClick={() => setMode("APPROVE")} disabled={!p.canonical_code} testId={`approve-${p.mapping_id}`}>Approve</Button>
        <Button size="sm" onClick={() => setMode("OVERRIDE")} testId={`override-${p.mapping_id}`}>Override target</Button>
        <Button size="sm" variant="danger" icon={<X size={12} />} onClick={() => setMode("REJECT")} testId={`reject-${p.mapping_id}`}>Reject</Button>
      </div>
      <Modal open={!!mode} title={`${mode === "REJECT" ? "Reject" : mode === "OVERRIDE" ? "Approve with a different target" : "Approve"}: ${p.source_value}`} onClose={() => setMode(null)} testId="decision-modal">
        <div className="space-y-3">
          <Notice>{p.mapping_type} <b>'{p.source_value}'</b>{p.canonical_value ? <> suggested as <b>'{p.canonical_value}'</b> ({pct(p.confidence, 0)} match)</> : " has no close match"}. Surfaced by {p.proposed_by}.</Notice>
          {mode === "OVERRIDE" && (
            <Field label="Canonical target">
              <select className={inputCls} value={code} onChange={(e) => setCode(e.target.value)} name="canonical">
                {(p.canonical_options ?? []).map((o: R) => <option key={o.code} value={o.code}>{o.label}</option>)}
              </select>
            </Field>
          )}
          <Field label={mode === "APPROVE" ? "Reason (optional)" : "Reason (required, recorded in the change history)"}>
            <textarea name="reason" data-testid="decision-reason" className={inputCls} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <div className="flex justify-end gap-2">
            <Button onClick={() => setMode(null)}>Cancel</Button>
            <Button variant={mode === "REJECT" ? "danger" : "primary"} busy={busy} disabled={mode !== "APPROVE" && !reason.trim()} onClick={go} testId="decision-confirm">Confirm</Button>
          </div>
        </div>
      </Modal>
    </>
  );
}

export default function Mappings() {
  const me = useMe();
  const opts = useOptions();
  const toast = useToast();
  const queue = useApi<R[]>("/api/mappings/queue");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const repo = useApi<R>(`/api/mappings${qs({ mapping_type: type, status })}`);
  const hist = useApi<R[]>("/api/mappings/history");
  const [add, setAdd] = useState(false);
  const [form, setForm] = useState({ mapping_type: "COUNTRY", source_value: "", canonical_code: "", reason: "" });
  const [retire, setRetire] = useState<R | null>(null);
  const [retireReason, setRetireReason] = useState("");
  const decide = can(me, "decide_mapping");
  const canonicals = useMemo(() => (repo.data?.entries ?? []).filter((e: R) => e.is_canonical && e.mapping_type === form.mapping_type && e.status === "APPROVED"), [repo.data, form.mapping_type]);

  const create = async () => {
    try {
      await post("/api/mappings", form);
      toast(`Alias '${form.source_value}' added`);
      setAdd(false); setForm({ ...form, source_value: "", reason: "" });
    } catch (e) { toast((e as Error).message, "error"); }
  };
  const doRetire = async () => {
    try { await post(`/api/mappings/${retire.mapping_id}/retire`, { reason: retireReason }); toast("Alias retired"); setRetire(null); setRetireReason(""); }
    catch (e) { toast((e as Error).message, "error"); }
  };

  return (
    <div data-testid="page-mappings">
      <PageHeader title="Mapping Management" icon={<GitCompareArrows size={18} />}
        subtitle="The central repository of approved business mappings (§5.4): headers, measures, worksheets (Actual / Budget / Projection), region, country, market, franchise, BU, product hierarchy and Base / NPI, with historical naming conventions. The validator proposes; the mapping owner decides."
        right={<SourceBar source={queue.source} note={queue.note} />} />
      <Card title="Approval queue" subtitle={decide ? "New or ambiguous values surfaced by validation, waiting for your decision" : "Read-only for your role: mapping owners and admins decide"} testId="approval-queue">
        <PageState q={queue}>{(rows) => rows.length === 0 ? <Notice tone="success">No mapping proposals are waiting.</Notice> : (
          <div className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-3">
            {rows.map((p: R) => {
              const ageH = p.proposed_at ? (Date.now() - new Date(p.proposed_at).getTime()) / 3.6e6 : 0;
              return (
                <div key={p.mapping_id} data-testid={`proposal-${p.mapping_id}`} className="rounded-md border border-warning/40 bg-warning/5 p-3">
                  <div className="flex flex-wrap items-center gap-2"><Badge tone="warning">{p.mapping_type}</Badge><StatusBadge status={p.status} />
                    <Badge tone={ageH > 72 ? "danger" : ageH > 24 ? "warning" : "neutral"}>{ageH < 1 ? "just now" : `${ageH.toFixed(0)} h old`}</Badge></div>
                  <div className="mt-2 text-[length:var(--text-ui-md)]"><b className="font-mono">'{p.source_value}'</b> <span className="text-muted-foreground">to</span>{" "}
                    {p.canonical_value ? <b>'{p.canonical_value}'</b> : <i className="text-muted-foreground">no suggestion</i>}
                    {p.confidence != null && <span className="ml-1 text-[length:var(--text-ui-xs)] text-muted-foreground">({pct(p.confidence, 0)} match)</span>}</div>
                  <div className="mt-1 text-[length:var(--text-ui-xs)] text-muted-foreground">From {p.origin_file ?? p.source_system} · {p.proposed_by} · {when(p.proposed_at)} · blocks {p.impacted_issues} open issue(s)</div>
                  {decide && <div className="mt-2"><Decide p={p} onDone={() => queue.reload()} /></div>}
                </div>
              );
            })}
          </div>
        )}</PageState>
      </Card>
      <div className="mt-4 grid gap-4 2xl:grid-cols-[1.6fr_1fr]">
        <Card title="Repository" subtitle="Approved canonical values, aliases and historical naming; pending, rejected and retired entries"
          actions={<>
            <Select label="Type" name="type" value={type} onChange={setType} options={[{ value: "", label: "All types" }, ...Object.entries(opts?.mapping_types ?? {}).map(([k, v]) => ({ value: k, label: v }))]} />
            <Select label="Status" name="status" value={status} onChange={setStatus} options={["", "APPROVED", "PENDING", "REJECTED", "RETIRED"].map((s) => ({ value: s, label: s || "All" }))} />
            {can(me, "create_mapping") && <Button size="sm" icon={<Plus size={12} />} onClick={() => setAdd(true)} testId="add-alias">Add alias</Button>}
          </>} testId="repository">
          <PageState q={repo}>{(d) => (
            <DataTable dense testId="repo-table" rows={d.entries} rowKey={(r: R) => String(r.mapping_id)} columns={[
              { key: "mapping_type", label: "Type", render: (r: R) => <Badge>{r.mapping_type}</Badge> },
              { key: "source_value", label: "Source value / alias", render: (r: R) => <span className="font-mono">{r.source_value}</span> },
              { key: "canonical_value", label: "Canonical", render: (r: R) => <span>{r.canonical_value ?? "-"} <span className="font-mono text-[length:var(--text-ui-xs)] text-muted-foreground">{r.canonical_code}</span></span> },
              { key: "parent_code", label: "Parent", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.parent_code ?? "-"}</span> },
              { key: "is_canonical", label: "Kind", render: (r: R) => r.is_canonical ? <Badge tone="primary">canonical</Badge> : <Badge>alias</Badge> },
              { key: "source_system", label: "Naming origin", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.source_system}</span> },
              { key: "status", label: "Status", render: (r: R) => <StatusBadge status={r.status} /> },
              { key: "act", label: "", render: (r: R) => !r.is_canonical && r.status === "APPROVED" && can(me, "create_mapping") ? <Button size="sm" variant="ghost" onClick={() => setRetire(r)}>Retire</Button> : null },
            ]} />
          )}</PageState>
        </Card>
        <Card title="Change history" subtitle="Every proposal, approval, override, rejection and retirement" testId="mapping-history">
          <PageState q={hist}>{(rows) => (
            <ul className="space-y-2">
              {rows.slice(0, 40).map((h: R) => (
                <li key={h.change_id} className="rounded-md border border-border p-2 text-[length:var(--text-ui-xs)]">
                  <div className="flex flex-wrap items-center gap-2"><StatusBadge status={h.action === "APPROVE" || h.action === "CREATE" ? "APPROVED" : h.action === "REJECT" ? "REJECTED" : h.action} />
                    <b>{h.action}</b><span className="text-muted-foreground">{when(h.at)} · {h.actor}</span></div>
                  {h.after && <div className="mt-1 font-mono">{Object.entries(h.after).map(([k, v]) => `${k}=${String(v)}`).join(" · ")}</div>}
                  {h.reason && <div className="mt-0.5 text-muted-foreground">Reason: {h.reason}</div>}
                </li>
              ))}
            </ul>
          )}</PageState>
        </Card>
      </div>
      <Modal open={add} title="Add an approved alias" onClose={() => setAdd(false)}>
        <div className="space-y-3">
          <Field label="Mapping type"><select className={inputCls} name="mtype" value={form.mapping_type} onChange={(e) => setForm({ ...form, mapping_type: e.target.value, canonical_code: "" })}>
            {Object.entries(opts?.mapping_types ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
          <Field label="Source value / alias"><input className={inputCls} name="source" value={form.source_value} onChange={(e) => setForm({ ...form, source_value: e.target.value })} /></Field>
          <Field label="Canonical target"><select className={inputCls} name="target" value={form.canonical_code} onChange={(e) => setForm({ ...form, canonical_code: e.target.value })}>
            <option value="">Choose...</option>{canonicals.map((c: R) => <option key={c.mapping_id} value={c.canonical_code}>{c.canonical_value}</option>)}</select></Field>
          <Field label="Reason"><input className={inputCls} name="reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><Button onClick={() => setAdd(false)}>Cancel</Button>
            <Button variant="primary" disabled={!form.source_value || !form.canonical_code || !form.reason} onClick={create}>Add</Button></div>
        </div>
      </Modal>
      <Modal open={!!retire} title={`Retire alias '${retire?.source_value}'`} onClose={() => setRetire(null)}>
        <Field label="Reason"><input className={inputCls} value={retireReason} onChange={(e) => setRetireReason(e.target.value)} /></Field>
        <div className="mt-3 flex justify-end gap-2"><Button onClick={() => setRetire(null)}>Cancel</Button><Button variant="danger" disabled={!retireReason} onClick={doRetire}>Retire</Button></div>
      </Modal>
    </div>
  );
}
