import { AnimatePresence, motion } from "framer-motion";
import {
  Activity, BarChart3, Bell, BookOpenCheck, ChevronLeft, ChevronRight, Database, FileSpreadsheet, GitCompareArrows, Layers3,
  ListChecks, Menu, Moon, Network, PieChart, Settings, ShieldCheck, Sun, Workflow, X,
} from "lucide-react";
import { Component, createContext, useContext, useEffect, useState, type ErrorInfo, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { getViewAs, setViewAs, useApi } from "../lib/api";
import { cx } from "./ui";

export interface Me {
  email: string; roles: string[]; is_admin: boolean; bootstrap_admin: boolean; view_as: string | null; effective_role: string;
  effective_role_label: string; effective_roles: string[]; permissions: Record<string, boolean>; roles_catalog: Record<string, string>;
}
const MeCtx = createContext<Me | null>(null);
export const useMe = () => useContext(MeCtx);
export const can = (me: Me | null, p: string) => !!me?.permissions?.[p];

export const NAV = [
  { to: "/how-it-works", label: "How It Works", icon: Workflow, group: "Overview" },
  { to: "/", label: "Readiness & Performance", icon: ShieldCheck, group: "Overview" },
  { to: "/submit", label: "Submit & Track", icon: FileSpreadsheet, group: "Finance data" },
  { to: "/exceptions", label: "Validation & Exceptions", icon: ListChecks, group: "Finance data" },
  { to: "/mappings", label: "Mapping Management", icon: GitCompareArrows, group: "Finance data" },
  { to: "/kpis", label: "KPI Performance", icon: BarChart3, group: "Analytics" },
  { to: "/demand-financial", label: "Demand vs Financial", icon: PieChart, group: "Analytics" },
  { to: "/plan-evolution", label: "Plan Evolution & Drivers", icon: Activity, group: "Analytics" },
  { to: "/base-npi", label: "Base vs NPI & Adjustments", icon: Layers3, group: "Analytics" },
  { to: "/dq", label: "DQ & Reconciliation", icon: BookOpenCheck, group: "Operations" },
  { to: "/monitoring", label: "Monitoring & Audit", icon: Network, group: "Operations" },
  { to: "/notifications", label: "Notifications", icon: Bell, group: "Operations" },
  { to: "/data-model", label: "Data Model", icon: Database, group: "Operations" },
  { to: "/admin", label: "Admin", icon: Settings, group: "Operations" },
];

export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) { return { error }; }
  componentDidCatch(error: Error, info: ErrorInfo) { console.warn("[page error]", error.message, info.componentStack?.split("\n")[1]?.trim()); }
  componentDidUpdate(prev: { resetKey?: string }) { if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null }); }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="m-6 rounded-[var(--radius)] border border-warning/40 bg-warning/10 p-5">
        <div className="font-bold">This page hit a rendering problem</div>
        <p className="mt-1 text-[length:var(--text-ui-sm)] text-muted-foreground">{this.state.error.message}. The rest of the app keeps working.</p>
        <button className="mt-3 rounded-md border border-border bg-card px-3 py-1.5 text-[length:var(--text-ui-sm)]" onClick={() => this.setState({ error: null })}>Retry</button>
      </div>
    );
  }
}

function useTheme(): [string, () => void] {
  const [t, setT] = useState(() => (typeof document !== "undefined" && document.documentElement.classList.contains("light") ? "light" : "dark"));
  useEffect(() => {
    document.documentElement.className = t;
    try { localStorage.setItem("uc13.theme", t); } catch { /* ignore */ }
  }, [t]);
  return [t, () => setT((x) => (x === "dark" ? "light" : "dark"))];
}

export function Shell({ children }: { children: ReactNode }) {
  const me = useApi<Me>("/api/me");
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("uc13.sidebar") === "1"; } catch { return false; } });
  const [mobile, setMobile] = useState(false);
  const [theme, toggle] = useTheme();
  const loc = useLocation();
  useEffect(() => { try { localStorage.setItem("uc13.sidebar", collapsed ? "1" : "0"); } catch { /* ignore */ } }, [collapsed]);
  useEffect(() => { setMobile(false); }, [loc.pathname]);
  const m = me.data;
  const viewAs = getViewAs();

  const nav = (compact: boolean) => (
    <nav aria-label="Main" className="flex flex-col gap-0.5 p-2">
      {["Overview", "Finance data", "Analytics", "Operations"].map((g) => (
        <div key={g} className="mb-1">
          {!compact && <div className="px-2 pb-1 pt-3 text-[length:var(--text-ui-xs)] font-semibold uppercase tracking-wider text-muted-foreground/80">{g}</div>}
          {NAV.filter((n) => n.group === g).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === "/"} title={n.label} data-testid={`nav-${n.to === "/" ? "home" : n.to.slice(1)}`}
              className={({ isActive }) => cx("flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[length:var(--text-ui-sm)] font-medium transition-colors",
                isActive ? "bg-primary/15 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground", compact && "justify-center")}>
              <n.icon size={17} aria-hidden className="shrink-0" />
              {!compact && <span className="truncate">{n.label}</span>}
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );

  return (
    <MeCtx.Provider value={m}>
      <div className="flex h-screen flex-col overflow-hidden">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-sidebar px-3">
          <button className="rounded p-1.5 hover:bg-muted md:hidden" aria-label="Open menu" onClick={() => setMobile(true)}><Menu size={18} /></button>
          <div className="flex items-center gap-2">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-primary font-black text-primary-foreground">13</div>
            <div className="leading-tight">
              <div className="text-[length:var(--text-ui-md)] font-bold">Finance, Operations & Demand Planning</div>
              <div className="text-[length:var(--text-ui-xs)] text-muted-foreground">Stryker UC-13 · unified intelligence platform</div>
            </div>
          </div>
          <div className="ml-auto flex items-center gap-2">
            {m?.is_admin && (
              <label className="hidden items-center gap-1.5 text-[length:var(--text-ui-xs)] text-muted-foreground sm:inline-flex">
                View as
                <select name="view-as" data-testid="view-as" value={viewAs ?? ""} onChange={(e) => setViewAs(e.target.value || null)}
                  className="rounded-md border border-border bg-card px-2 py-1 text-[length:var(--text-ui-sm)] text-foreground">
                  <option value="">My roles (admin)</option>
                  {Object.entries(m.roles_catalog).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </label>
            )}
            {m && (
              <div className="hidden text-right leading-tight lg:block" data-testid="identity">
                <div className="text-[length:var(--text-ui-xs)] font-semibold">{m.email}</div>
                <div className={cx("text-[length:var(--text-ui-xs)]", m.view_as ? "text-warning" : "text-muted-foreground")}>
                  {m.view_as ? `Viewing as ${m.effective_role_label}` : m.effective_role_label}
                </div>
              </div>
            )}
            <button onClick={toggle} aria-label="Toggle theme" data-testid="theme-toggle" className="rounded-md border border-border p-1.5 hover:bg-muted">
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>
          </div>
        </header>
        <div className="flex min-h-0 flex-1">
          <aside className={cx("hidden shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-[width] duration-200 md:flex", collapsed ? "w-[64px]" : "w-[248px]")}>
            <div className="min-h-0 flex-1 overflow-y-auto">{nav(collapsed)}</div>
            <button onClick={() => setCollapsed((c) => !c)} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} data-testid="sidebar-toggle"
              className="flex items-center justify-center gap-1 border-t border-sidebar-border p-2 text-[length:var(--text-ui-xs)] text-muted-foreground hover:bg-muted">
              {collapsed ? <ChevronRight size={15} /> : <><ChevronLeft size={15} /> Collapse</>}
            </button>
          </aside>
          <AnimatePresence>
            {mobile && (
              <div className="fixed inset-0 z-40 md:hidden">
                <motion.div className="absolute inset-0 bg-black/50" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobile(false)} />
                <motion.aside initial={{ x: -280 }} animate={{ x: 0 }} exit={{ x: -280 }} transition={{ type: "spring", stiffness: 260, damping: 30 }}
                  className="absolute inset-y-0 left-0 w-[260px] overflow-y-auto border-r border-border bg-sidebar">
                  <button className="m-2 rounded p-1.5 hover:bg-muted" aria-label="Close menu" onClick={() => setMobile(false)}><X size={18} /></button>
                  {nav(false)}
                </motion.aside>
              </div>
            )}
          </AnimatePresence>
          <main className="min-w-0 flex-1 overflow-y-auto" id="main">
            <div className="mx-auto max-w-[1680px] p-4 md:p-6">{children}</div>
          </main>
        </div>
      </div>
    </MeCtx.Provider>
  );
}
