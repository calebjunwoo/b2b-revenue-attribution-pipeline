/**
 * The last link in the SQL = API = UI chain.
 * test-fixtures/overview-*.json are written by pytest (tests/test_api.py) from real API responses, and that test
 * checks they match mart.kpi_results (SQL). Here we check that the UI renders those API values unchanged.
 */
import { describe, expect, it } from "vitest";
import { render } from "@testing-library/react";
import fs from "node:fs";
import path from "node:path";
import { KpiTable } from "@/components/KpiTable";
import { formatValue, NULL_TEXT } from "@/lib/format";
import type { Envelope, Overview } from "@/lib/types";

const dir = path.join(__dirname, "..", "test-fixtures");
const files = fs.readdirSync(dir).filter((f) => f.startsWith("overview-") && f.endsWith(".json"));

describe("KpiTable renders API values exactly", () => {
  it("has fixtures for every period", () => {
    expect(files.length).toBeGreaterThanOrEqual(4);
  });
  for (const f of files) {
    it(f, () => {
      const env = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8")) as Envelope<Overview>;
      const { container, unmount } = render(<KpiTable kpis={env.data.kpis} period={env.data.period.period_label} />);
      expect(env.data.kpis).toHaveLength(20);
      for (const k of env.data.kpis) {
        const cell = container.querySelector(`[data-kpi="${k.kpi_name}"]`) as HTMLElement;
        expect(cell, k.kpi_name).not.toBeNull();
        expect(cell.dataset.value).toBe(k.value ?? "null");
        expect(cell.textContent).toBe(formatValue(k.value, k.unit, k.currency));
        if (k.value === null) expect(cell.textContent).toBe(NULL_TEXT);
      }
      unmount();
    });
  }
});

describe("formatValue", () => {
  it("never shows NULL as zero", () => {
    expect(formatValue(null, "ratio", null)).toBe(NULL_TEXT);
    expect(formatValue("0", "ratio", null)).toBe("0.0000");
  });
  it("formats currency with code", () => {
    expect(formatValue("131453.31", "currency", "AUD")).toContain("131,453.31");
  });
});
