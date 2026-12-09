import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { NAV, Shell } from "../components/Shell";
import { ToastProvider } from "../components/ui";
import Exceptions from "../pages/Exceptions";
import Mappings from "../pages/Mappings";
import PlanEvolution from "../pages/PlanEvolution";
import Readiness from "../pages/Readiness";
import Submit from "../pages/Submit";
import BaseNpi from "../pages/BaseNpi";
import Kpis from "../pages/Kpis";
import { fixture, installFetch } from "./fixtures";

function wrap(ui: ReactNode, path = "/") {
  return render(ui, { wrapper: ({ children }) => <MemoryRouter initialEntries={[path]}><ToastProvider><Shell>{children}</Shell></ToastProvider></MemoryRouter> });
}

beforeEach(() => { installFetch(); localStorage.clear(); });

describe("shell", () => {
  it("puts How It Works first in the sidebar and shows the admin role switcher", async () => {
    expect(NAV[0].label).toBe("How It Works");
    wrap(<div />);
    await waitFor(() => expect(screen.getByTestId("view-as")).toBeInTheDocument());
    expect(screen.getByTestId("identity")).toHaveTextContent("deployer@example.com");
  });
});

describe("readiness home", () => {
  it("answers the five business questions with a reconciling driver waterfall", async () => {
    wrap(<Readiness />);
    await waitFor(() => expect(screen.getByTestId("readiness-verdict")).toHaveTextContent("NOT READY"));
    for (const n of [1, 2, 3, 4, 5]) expect(screen.getByTestId(`q${n}`)).toBeInTheDocument();
    expect(screen.getByTestId("q5-reconciles")).toHaveTextContent("Reconciles");
    expect(within(screen.getByTestId("mini-waterfall")).getByText("Starting demand plan")).toBeInTheDocument();
    expect(screen.getByTestId("source-pill")).toHaveTextContent("Lakebase + Unity Catalog");
  });

  it("labels a degraded (synthetic) response amber", async () => {
    const r = fixture("readiness") as Record<string, unknown>;
    installFetch({ readiness: { ...r, source: "synthetic", note: "SQL warehouse unavailable" } });
    wrap(<Readiness />);
    await waitFor(() => expect(screen.getByTestId("source-pill")).toHaveTextContent("Synthetic"));
  });
});

describe("decomposition", () => {
  it("shows the waterfall and that the movements reconcile to the cent", async () => {
    wrap(<PlanEvolution />, "/plan-evolution");
    await waitFor(() => expect(screen.getByTestId("dec-reconciles")).toHaveTextContent("Reconciles to the cent"));
    const steps = screen.getByTestId("dec-steps");
    expect(within(steps).getByText("Actualization impact")).toBeInTheDocument();
    expect(within(steps).getByText("-$4.7M")).toBeInTheDocument();
    expect(within(steps).getByText("$1,647.6M")).toBeInTheDocument();
    expect(within(steps).getByText("$1,634.1M")).toBeInTheDocument();
  });
});

describe("submit & exceptions", () => {
  it("lists sample workbooks and submissions with the stage tracker", async () => {
    wrap(<Submit />, "/submit");
    await waitFor(() => expect(screen.getByTestId("samples")).toHaveTextContent("FY26_P09_Finance_Pack_v1.xlsx"));
    await waitFor(() => expect(screen.getByTestId("submissions-table")).toHaveTextContent("FIN-2026-09-V1"));
    expect(screen.getByTestId("upload-submit")).toBeDisabled();
  });

  it("renders the §5.5 exception report with expected vs received", async () => {
    wrap(<Exceptions />, "/exceptions?submission=FIN-2026-09-V1");
    await waitFor(() => expect(screen.getByTestId("issues-table")).toHaveTextContent("Unrecognized column header"));
    const t = screen.getByTestId("issues-table");
    expect(t).toHaveTextContent("Net Revenue USD");
    expect(t).toHaveTextContent("#REF!");
    expect(t).toHaveTextContent("Missing mandatory column");
    expect(t).toHaveTextContent("Ortho & Spine");
    expect(screen.getByTestId("check-FORMULA_ERRORS")).toHaveTextContent("FAIL");
  });
});

describe("mapping approvals", () => {
  it("requires a reason to reject a proposal", async () => {
    const calls = installFetch();
    wrap(<Mappings />, "/mappings");
    const q = fixture("mapping_queue") as { data: { mapping_id: number; source_value: string }[] };
    const fr = q.data.find((p) => p.source_value === "Ortho & Spine")!;
    await waitFor(() => expect(screen.getByTestId(`reject-${fr.mapping_id}`)).toBeInTheDocument());
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`reject-${fr.mapping_id}`));
    expect(screen.getByTestId("decision-confirm")).toBeDisabled();
    await user.type(screen.getByTestId("decision-reason"), "Not an approved franchise");
    expect(screen.getByTestId("decision-confirm")).toBeEnabled();
    await user.click(screen.getByTestId("decision-confirm"));
    await waitFor(() => expect(calls.some((c) => c === `POST /api/mappings/${fr.mapping_id}/decision`)).toBe(true));
  });
});

describe("analytics pages", () => {
  it("renders KPI tiles for the §7 list", async () => {
    wrap(<Kpis />, "/kpis");
    await waitFor(() => expect(screen.getByTestId("kpi-SALES")).toBeInTheDocument());
    for (const c of ["VMC", "CTS", "BACKORDER_PCT", "GROSS_DII", "NET_DII", "EO_INVENTORY", "FORECAST_ACCURACY", "FORECAST_BIAS", "NRP_ACCURACY"]) {
      expect(screen.getByTestId(`kpi-${c}`)).toBeInTheDocument();
    }
  });

  it("shows the adjustment example with and without adjustments", async () => {
    wrap(<BaseNpi />, "/base-npi?tab=adj");
    await waitFor(() => expect(screen.getByTestId("adj-tiles")).toBeInTheDocument());
    expect(screen.getByTestId("adj-with")).toHaveTextContent("base + adjustments = adjusted");
  });
});
