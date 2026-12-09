import { Database } from "lucide-react";
import { useMemo } from "react";
import { PageState } from "../components/common";
import { Badge, Card, DataTable, PageHeader, SourcePill } from "../components/ui";
import { useApi } from "../lib/api";
import { ErExplorer, toErModel } from "../modules/datamodel";
import { ErBoundary } from "../modules/datamodel/ui";

/* eslint-disable @typescript-eslint/no-explicit-any */
type R = any;

export default function DataModel() {
  const q = useApi<R>("/api/data-model");
  const model = useMemo(() => (q.data ? toErModel(q.data) : null), [q.data]);
  const dark = typeof document !== "undefined" && document.documentElement.classList.contains("dark");
  return (
    <div data-testid="page-data-model">
      <PageHeader title="Data Model" icon={<Database size={18} />}
        subtitle="Architecture to columns: systems of record outside the Databricks boundary, the medallion layers in Unity Catalog and the app's operational state in Lakebase. Descriptions are the Unity Catalog / Postgres COMMENTs; foreign keys are declared logical links." />
      <PageState q={q}>{(d) => (
        <div className="space-y-4">
          {model && (
            <ErBoundary>
              <ErExplorer model={model} filePrefix="stryker-uc13-data-model" dark={dark} sourceSlot={<SourcePill source={q.source} note={q.note} />} />
            </ErBoundary>
          )}
          {d.relationship_problems?.length > 0 && <Badge tone="danger">{d.relationship_problems.length} relationship problem(s)</Badge>}
          <Card title="Table listing" subtitle={`${d.catalog}.${d.schema} (Unity Catalog) and ${d.lakebase.schema} (Lakebase)`} testId="table-listing">
            <DataTable dense rows={[
              ...d.schemas.flatMap((s: R) => s.tables.map((t: R) => ({ ...t, store: "Unity Catalog" }))),
              ...d.lakebase.tables.map((t: R) => ({ ...t, layer: "lakebase", store: "Lakebase" })),
            ]} rowKey={(r: R) => `${r.store}-${r.name}`} columns={[
              { key: "layer", label: "Layer", render: (r: R) => <Badge tone={r.layer === "gold" ? "warning" : r.layer === "silver" ? "info" : r.layer === "lakebase" ? "success" : "primary"}>{r.layer}</Badge> },
              { key: "name", label: "Table", render: (r: R) => <span className="font-mono">{r.name}</span> },
              { key: "row_count", label: "Rows", align: "right" },
              { key: "primary_key", label: "Key", render: (r: R) => <span className="font-mono text-[length:var(--text-ui-xs)]">{(r.primary_key ?? []).join(", ")}</span> },
              { key: "comment", label: "Description", render: (r: R) => <span className="text-[length:var(--text-ui-xs)]">{r.comment}</span> },
            ]} />
          </Card>
        </div>
      )}</PageState>
    </div>
  );
}
