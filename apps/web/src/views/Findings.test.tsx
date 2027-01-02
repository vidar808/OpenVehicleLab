import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { FindingRec } from "../api";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS, type TempUnit } from "../format";
import { LiveStore } from "../store";
import { ExampleLimits, FindingsPanel } from "./Findings";
import { Glance } from "./Glance";

afterEach(cleanup);

const spread: FindingRec = {
  record: "finding", rule_id: "battery.block_spread", rule_version: "0.1.0", state: "updated",
  basis: "illustrative", title: "Battery block voltage spread", proposed: "advisory", assessment: "unknown",
  signals: [], value: 0.22, threshold: 0.30, unit: "V", context: { lowest: "09" },
  explanation: "Block spread 0.22 V exceeds 0.30 V", since_ns: 0, t_ns: 2e9, epoch: 1,
};

function mount(rows: FindingRec[], temp: TempUnit = "C", engineering = false) {
  const store = new LiveStore();
  store.state.findings = Object.fromEntries(rows.map(row => [row.rule_id, row]));
  const goTo = vi.fn();
  const app = { store, goTo, settings: { ...DEFAULT_SETTINGS, temp, engineering }, catalog: [] } as unknown as AppContextValue;
  render(<AppContext.Provider value={app}>
    <ExampleLimits />
    <Glance onExit={vi.fn()} />
    <FindingsPanel prefixes={["battery", "mil", "coolant"]} />
  </AppContext.Provider>);
  return goTo;
}

it("keeps a module warning and its badge separate from a recovering example", () => {
  const goTo = mount([spread, { ...spread, rule_id: "mil.on", title: "Lamp on", basis: "vehicle_reported",
    proposed: "critical", explanation: "Lamp commanded on" }]);
  const examples = screen.getByRole("list", { name: "Example rule results" });
  expect(within(examples).getAllByRole("listitem")).toHaveLength(1);
  expect(examples.textContent).toContain("0.220 V spread · reference 0.30 V");
  expect(examples.textContent).toContain("Session time 2.0 s");
  expect(examples.textContent).toContain("Assessment withheld");
  expect(document.body.textContent).not.toContain("exceeds");
  expect(screen.getByText("1 item needs attention: Lamp on")).toBeTruthy();
  expect(screen.getByText(/1 example rule/)).toBeTruthy();
  expect(screen.getByText("Proposed: critical").getAttribute("data-tone")).toBe("red");
  expect(screen.queryByText("Proposed: advisory")).toBeNull();
  fireEvent.click(within(examples).getByRole("button", { name: /View battery/ }));
  expect(goTo).toHaveBeenCalledWith("battery");
});

it.each([false, true])("limits rule identifiers to engineering mode (%s)", engineering => {
  mount([spread], "C", engineering);
  for (const area of [screen.getByRole("list", { name: "Example rule results" }), screen.getByRole("region", { name: "Findings" })]) {
    expect(area.textContent).toContain(spread.title);
    expect(area.textContent).toContain("Rule v0.1.0");
    expect(area.textContent?.includes(spread.rule_id)).toBe(engineering);
    if (!engineering) expect(area.outerHTML).not.toContain(spread.rule_id);
  }
});

it.each(["cleared", "unknown"] as const)("keeps the %s history out of both active lists", state => {
  mount([{ ...spread, state, explanation: "Last rule event" }]);
  expect(screen.queryByRole("list", { name: "Example rule results" })).toBeNull();
  expect(screen.queryByText(/example rule/)).toBeNull();
  expect(screen.getByText("No attention items in the available data")).toBeTruthy();
  expect(screen.getByText("Last rule event")).toBeTruthy();
  expect(screen.getByText(state === "cleared" ? "Cleared" : "No current conclusion")).toBeTruthy();
  expect(screen.queryByText(/Proposed:/)).toBeNull();
});

it("converts temperature differences independently of absolute coolant readings", () => {
  mount([
    { ...spread, rule_id: "battery.sensor_step", value: -20, threshold: 10, unit: "degC", context: { channel: "TB2" } },
    { ...spread, rule_id: "battery.temperature_spread", value: 7, threshold: 6, unit: "degC", context: { highest: "TB3" } },
    { ...spread, rule_id: "coolant.high", value: 102, threshold: 104, unit: "degC" },
  ], "F");
  const list = screen.getByRole("list", { name: "Example rule results" });
  expect(list.textContent).toContain("TB2 changed by -36.0 °F · reference 18 °F");
  expect(list.textContent).toContain("12.6 °F difference · reference 10.8 °F · highest TB3");
  expect(list.textContent).toContain("215.6 °F · reference 219.2 °F");
  expect(screen.getByText(/3 example rules/)).toBeTruthy();
});
