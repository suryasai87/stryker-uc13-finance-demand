import { Bell, Play, Send } from "lucide-react";
import { useState } from "react";
import { PageState, SourceBar } from "../components/common";
import { can, useMe } from "../components/Shell";
import { Badge, Button, Card, DataTable, Notice, PageHeader, SeverityBadge, StatusBadge, useToast } from "../components/ui";
import { post, useApi } from "../lib/api";
import { when } from "../lib/format";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function Notifications() {
  const q = useApi<R>("/api/notifications");
  const me = useMe();
  const toast = useToast();
  const [open, setOpen] = useState<number | null>(null);
  const evaluate = async () => {
    try { const r = await post<R>("/api/notifications/evaluate", {}); toast(`${r.data.created.length} new reminder(s) / escalation(s)`); }
    catch (e) { toast((e as Error).message, "error"); }
  };
  const resend = async (id: number) => {
    try { const r = await post<R>(`/api/notifications/${id}/resend`, {}); toast(`Delivery: ${r.data.status}`); } catch (e) { toast((e as Error).message, "error"); }
  };
  return (
    <div data-testid="page-notifications">
      <PageHeader title="Notifications" icon={<Bell size={18} />}
        subtitle="Every message the platform sends: exception feedback to submitters, approval requests to mapping owners, completion and failure notices, and SLA reminders / escalations computed by rules."
        right={<SourceBar source={q.source} note={q.note} />} />
      <PageState q={q}>{(d) => (
        <div className="space-y-4">
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Delivery adapters">
              <div className="space-y-2 text-[length:var(--text-ui-sm)]">
                <div className="flex items-center justify-between"><span>Email (SMTP)</span><Badge tone={d.adapters.email.startsWith("SMTP") ? "success" : "info"}>{d.adapters.email}</Badge></div>
                <div className="flex items-center justify-between"><span>Microsoft Teams (Adaptive Card webhook)</span><Badge tone={d.adapters.teams.startsWith("Webhook") ? "success" : "info"}>{d.adapters.teams}</Badge></div>
                <Notice>No mailbox or Teams webhook is configured in this demo workspace, so messages are marked SIMULATED and shown here with their full content.</Notice>
              </div>
            </Card>
            <Card title="Reminder and escalation rules" actions={can(me, "run_rules") && <Button size="sm" icon={<Play size={12} />} onClick={evaluate} testId="evaluate-rules">Evaluate now</Button>}>
              <ul className="space-y-1.5 text-[length:var(--text-ui-sm)]">
                <li><b>R1 Mapping approval SLA</b>: reminder to mapping owners after {d.rules.R1_MAPPING_SLA.reminder_h} h, escalation to admins after {d.rules.R1_MAPPING_SLA.escalate_h} h.</li>
                <li><b>R2 Open blocking exceptions</b>: reminder to the submitter after {d.rules.R2_EXCEPTION_SLA.reminder_h} h, escalation after {d.rules.R2_EXCEPTION_SLA.escalate_h} h.</li>
                <li><b>R3 Publish stalled</b>: alert to admins when a run is still running after {d.rules.R3_PUBLISH_STALLED.alert_min} min.</li>
                <li className="text-[length:var(--text-ui-xs)] text-muted-foreground">Evaluated every 5 minutes in the background; each message has a dedupe key, so nothing is sent twice.</li>
              </ul>
            </Card>
          </div>
          <Card title="Outbox" subtitle={`${d.messages.length} message(s)`} testId="outbox">
            <DataTable rows={d.messages} rowKey={(r: R) => String(r.message_id)} onRow={(r: R) => setOpen(open === r.message_id ? null : r.message_id)} columns={[
              { key: "created_at", label: "Queued", render: (r: R) => when(r.created_at) },
              { key: "channel", label: "Channel", render: (r: R) => <Badge>{r.channel}</Badge> },
              { key: "severity", label: "Severity", render: (r: R) => <SeverityBadge severity={r.severity} /> },
              { key: "subject", label: "Subject", render: (r: R) => (
                <div><div className="font-semibold">{r.subject}</div>
                  {open === r.message_id && <pre className="mt-2 max-w-3xl whitespace-pre-wrap rounded-md border border-border bg-muted/50 p-2 font-mono text-[length:var(--text-ui-xs)]">{r.body}</pre>}
                </div>) },
              { key: "recipients", label: "To", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.recipients}</span> },
              { key: "rule", label: "Rule", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{r.rule}</span> },
              { key: "status", label: "Status", render: (r: R) => <div className="flex items-center gap-1"><StatusBadge status={r.status} />
                {can(me, "resend_notification") && <button aria-label="Resend" title="Resend" className="rounded p-1 hover:bg-muted" onClick={(e) => { e.stopPropagation(); resend(r.message_id); }}><Send size={12} /></button>}</div> },
            ]} />
          </Card>
        </div>
      )}</PageState>
    </div>
  );
}
