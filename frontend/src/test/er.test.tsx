import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ErExplorer, toErModel } from "../modules/datamodel";
import { fixture } from "./fixtures";

const payload = (fixture("data_model") as { data: unknown }).data;

describe("ER adapter", () => {
  it("maps the UC-13 payload without deriving anything client-side", () => {
    const m = toErModel(payload);
    expect(m.tables.length).toBe(40 + 12);
    expect(m.derived).toEqual({ domains: false, relationships: false, architecture: false, primaryKeys: false });
    expect(m.relationships.length).toBeGreaterThanOrEqual(25);
    expect(new Set(m.tables.map((t) => t.lane))).toEqual(new Set(["bronze", "silver", "gold", "lakebase"]));
    expect(m.architecture.nodes.some((n) => n.zone === "outside" && n.label === "SAP ECC")).toBe(true);
  });

  it("renders the architecture level", async () => {
    render(<ErExplorer model={toErModel(payload)} filePrefix="uc13" />);
    await waitFor(() => expect(screen.getByTestId("erd-canvas")).toHaveAttribute("data-level", "architecture"), { timeout: 8000 });
  });
});
