// Serves the offline API payloads (dumped by scripts/dump_fixtures.py from the real backend with fakes) to fetch.
import { vi } from "vitest";

const files = import.meta.glob("./fixtures/*.json", { eager: true, import: "default" }) as Record<string, unknown>;
const F = (k: string) => files[`./fixtures/${k}.json`];
const ROUTES: [RegExp, string][] = [
  [/^\/api\/me/, "me"], [/^\/api\/options/, "options"], [/^\/api\/readiness/, "readiness"], [/^\/api\/monitoring/, "monitoring"],
  [/^\/api\/submissions\/[^/]+$/, "submission"], [/^\/api\/submissions/, "submissions"], [/^\/api\/exceptions/, "exceptions"],
  [/^\/api\/mappings\/queue/, "mapping_queue"], [/^\/api\/mappings\/history/, "mapping_history"], [/^\/api\/mappings/, "mappings"],
  [/^\/api\/kpis/, "kpis"], [/^\/api\/demand-financial/, "demand_financial"], [/^\/api\/quarterly/, "quarterly"],
  [/^\/api\/plan-evolution/, "plan_evolution"], [/^\/api\/decomposition/, "decomposition"], [/^\/api\/base-npi/, "base_npi"],
  [/^\/api\/adjustments/, "adjustments"], [/^\/api\/dq/, "dq"], [/^\/api\/notifications/, "notifications"], [/^\/api\/data-model/, "data_model"],
  [/^\/api\/admin\/roles/, "roles"], [/^\/api\/admin\/audit/, "audit"], [/^\/api\/admin\/settings/, "settings"],
  [/^\/api\/platform\/resources/, "platform"], [/^\/api\/samples/, "samples"],
];

export function fixture(name: string): unknown { return F(name); }

export function installFetch(overrides: Record<string, unknown> = {}) {
  const calls: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    calls.push(`${init?.method ?? "GET"} ${url.pathname}${url.search}`);
    const hit = ROUTES.find(([re]) => re.test(url.pathname));
    const body = hit ? (overrides[hit[1]] ?? F(hit[1])) : { error: "not found" };
    return new Response(JSON.stringify(body), { status: hit ? 200 : 404, headers: { "Content-Type": "application/json" } });
  }));
  return calls;
}
