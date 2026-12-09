import { RotateCcw, Settings, UserPlus } from "lucide-react";
import { useState } from "react";
import { PageState, SourceBar } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, Field, Modal, Notice, PageHeader, inputCls, useToast } from "../components/ui";
import { post, useApi } from "../lib/api";
import { when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function Admin() {
  const me = useMe();
  const toast = useToast();
  const roles = useApi<R>("/api/admin/roles");
  const audit = useApi<R[]>("/api/admin/audit");
  const settings = useApi<R>("/api/admin/settings");
  const [form, setForm] = useState({ user_email: "", role: "FINANCE_SUBMITTER", reason: "" });
  const [reset, setReset] = useState(false);
  const [confirm, setConfirm] = useState("");
  const admin = can(me, "manage_roles");
  const grant = async () => {
    try { await post("/api/admin/roles", form); toast(`Granted ${form.role} to ${form.user_email}`); setForm({ ...form, user_email: "", reason: "" }); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const revoke = async (r: R) => {
    try { await post("/api/admin/roles/revoke", { user_email: r.user_email, role: r.role, reason: "Revoked from the admin page" }); toast(`Revoked ${r.role}`); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const doReset = async () => {
    try { const r = await post<R>("/api/admin/reset-demo", { confirm }); toast(`Demo reset: restoring ${r.data.restored_period} (run ${r.data.run_id})`); setReset(false); setConfirm(""); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  return (
    <div data-testid="page-admin">
      <PageHeader title="Admin" icon={<Settings size={18} />}
        subtitle="Role assignments (Finance submitter, Mapping owner, Demand planner, Reporting / Admin), the audit trail of every write, configuration and the presenter's demo reset."
        right={<SourceBar source={roles.source} note={roles.note} />} />
      {!admin && <div className="mb-4"><Notice tone="warning">Read-only: only Reporting / Admin can assign roles. Admins can use "View as" in the header to walk every persona.</Notice></div>}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Role assignments" subtitle="Stored in Lakebase; every grant and revoke is audited; the last admin cannot be removed" testId="role-assignments">
          {admin && (
            <div className="mb-3 grid gap-2 md:grid-cols-[1.4fr_1fr_1fr_auto]">
              <Field label="User e-mail"><input className={inputCls} name="user_email" data-testid="grant-email" value={form.user_email} onChange={(e) => setForm({ ...form, user_email: e.target.value })} placeholder="user e-mail" /></Field>
              <Field label="Role"><select className={inputCls} name="role" data-testid="grant-role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                {Object.entries(me?.roles_catalog ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
              <Field label="Reason"><input className={inputCls} name="reason" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></Field>
              <div className="flex items-end"><Button variant="primary" icon={<UserPlus size={13} />} disabled={!form.user_email} onClick={grant} testId="grant-submit">Grant</Button></div>
            </div>
          )}
          <PageState q={roles}>{(d) => (
            <>
              <DataTable dense testId="roles-table" rows={d.assignments} rowKey={(r: R) => `${r.user_email}-${r.role}`} columns={[
                { key: "user_email", label: "User" },
                { key: "role", label: "Role", render: (r: R) => <Badge tone="primary">{me?.roles_catalog?.[r.role] ?? r.role}</Badge> },
                { key: "granted_by", label: "Granted by", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.granted_by}</span> },
                { key: "granted_at", label: "When", render: (r: R) => when(r.granted_at) },
                { key: "act", label: "", render: (r: R) => admin ? <Button size="sm" variant="ghost" onClick={() => revoke(r)} testId={`revoke-${r.user_email}-${r.role}`}>Revoke</Button> : null },
              ]} />
              <div className="mt-2 text-[length:var(--text-ui-xs)] text-muted-foreground">Bootstrap admins (deployer, set at deploy time): {d.bootstrap_admins.join(", ") || "none"}</div>
              <div className="mt-3"><DataTable dense testId="role-audit" rows={d.audit} rowKey={(r: R) => String(r.audit_id)} columns={[
                { key: "at", label: "When", render: (r: R) => when(r.at) },
                { key: "action", label: "Action", render: (r: R) => <Badge>{r.action}</Badge> },
                { key: "user_email", label: "User" }, { key: "role", label: "Role" }, { key: "actor", label: "By" },
              ]} /></div>
            </>
          )}</PageState>
        </Card>
        <Card title="Configuration" testId="settings">
          <PageState q={settings}>{(s) => (
            <dl className="grid grid-cols-[180px_1fr] gap-x-3 gap-y-1.5 text-[length:var(--text-ui-sm)]">
              {[["App", s.app], ["Unity Catalog", `${s.catalog}.${s.schema}`], ["Volume", s.volume], ["SQL warehouse", s.warehouse_id], ["Publish job", s.publish_job_id],
                ["Lakebase endpoint", s.lakebase_endpoint], ["Postgres schema", s.pg_schema], ["Lakebase ready", String(s.lakebase_ready)],
                ["E-mail adapter", s.smtp ? "SMTP configured" : "simulated"], ["Teams adapter", s.teams ? "webhook configured" : "simulated"],
                ["Demo calendar", `FY${s.demo_calendar.fiscal_year}: ERP closed through ${s.demo_calendar.latest_erp_actual}; baseline published ${s.demo_calendar.baseline_published}; demo period ${s.demo_calendar.demo_period}`]]
                .map(([k, v]) => [<dt key={`k${k}`} className="text-muted-foreground">{k}</dt>, <dd key={`v${k}`} className="break-all font-mono text-[length:var(--text-ui-xs)]">{v}</dd>])}
            </dl>
          )}</PageState>
          {can(me, "reset_demo") && (
            <div className="mt-4 rounded-md border border-destructive/40 p-3">
              <div className="font-semibold">Demo reset</div>
              <p className="text-[length:var(--text-ui-xs)] text-muted-foreground">Re-seeds the operational tables (role assignments are kept) and runs the publish job in rollback mode so analytics return to the {settings.data?.demo_calendar?.baseline_published} baseline.</p>
              <Button size="sm" variant="danger" icon={<RotateCcw size={12} />} onClick={() => setReset(true)} testId="reset-open">Reset demo...</Button>
            </div>
          )}
        </Card>
      </div>
      <Card title="Audit log" subtitle="Every write made through the app" className="mt-4" testId="audit-log">
        <PageState q={audit}>{(rows) => (
          <DataTable dense rows={rows} rowKey={(r: R) => String(r.audit_id)} columns={[
            { key: "at", label: "When", render: (r: R) => when(r.at) },
            { key: "actor", label: "Actor" },
            { key: "effective_role", label: "As role", render: (r: R) => <Badge>{r.effective_role}</Badge> },
            { key: "action", label: "Action", render: (r: R) => <b>{r.action}</b> },
            { key: "entity", label: "Entity", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.entity_type}:{r.entity_id}</span> },
            { key: "detail", label: "Detail", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{JSON.stringify(r.detail)}</span> },
          ]} />
        )}</PageState>
      </Card>
      <Modal open={reset} title="Reset the demo?" onClose={() => setReset(false)} testId="reset-modal">
        <p className="mb-3 text-[length:var(--text-ui-sm)]">This clears submissions, exceptions, mapping decisions and the outbox created during the demo. Type RESET to confirm.</p>
        <input className={inputCls} value={confirm} onChange={(e) => setConfirm(e.target.value)} data-testid="reset-confirm" />
        <div className="mt-3 flex justify-end gap-2"><Button onClick={() => setReset(false)}>Cancel</Button><Button variant="danger" disabled={confirm !== "RESET"} onClick={doReset} testId="reset-submit">Reset</Button></div>
      </Modal>
    </div>
  );
}
