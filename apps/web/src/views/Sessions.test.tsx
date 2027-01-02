import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AppContext, type AppContextValue } from "../context";
import { DEFAULT_SETTINGS } from "../format";
import { LiveStore } from "../store";
import { Sessions } from "./Sessions";

afterEach(cleanup);

function setup(loading = false) {
  const startSimulation = vi.fn(async () => ({}));
  const context = {
    api: { startSimulation, sessions: async () => ({ recorded: [] }), get: async () => ({ plans: [] }) },
    notify: vi.fn(), store: new LiveStore(), settings: DEFAULT_SETTINGS, catalog: [],
    caps: { scenarios: [
      { name: "normal", description: "Short run", default_duration_s: 75 },
      { name: "full_trip", description: "Long run", default_duration_s: 300 },
    ] },
  } as unknown as AppContextValue;
  const form = (value: AppContextValue) => <AppContext.Provider value={value}><Sessions /></AppContext.Provider>;
  const view = render(form(loading ? { ...context, caps: null } : context));
  return {
    startSimulation,
    loadScenarios: () => view.rerender(form(context)),
    scenario: screen.getByLabelText("Scenario"),
    duration: screen.getByRole("spinbutton", { name: /Duration/ }) as HTMLInputElement,
    start: screen.getByRole("button", { name: "Start simulation" }),
  };
}

it("uses the selected scenario's duration in simulated seconds, independent of speed", async () => {
  const { startSimulation, scenario, duration, start } = setup();
  expect(duration.value).toBe("75");
  fireEvent.change(duration, { target: { value: "10" } });
  fireEvent.change(scenario, { target: { value: "full_trip" } });
  fireEvent.change(screen.getByLabelText("Speed"), { target: { value: "20" } });
  expect(duration.value).toBe("300");
  expect(screen.getByText(/about 15 s/i)).toBeTruthy();
  fireEvent.click(start);
  await waitFor(() => expect(startSimulation).toHaveBeenCalledWith({
    scenario: "full_trip", duration_s: 300, speed: 20, record: true,
  }));
});

it("only sends an unlimited duration on explicit request and restores the custom value", async () => {
  const { startSimulation, duration, start } = setup();
  for (const value of ["", "0", "1.5", "86401"]) {
    fireEvent.change(duration, { target: { value } });
    fireEvent.click(start);
    fireEvent.submit(duration.form!);
  }
  expect(startSimulation).not.toHaveBeenCalled();
  fireEvent.change(duration, { target: { value: "42" } });
  const unlimited = screen.getByLabelText("Run until stopped");
  fireEvent.click(unlimited);
  expect(duration.disabled).toBe(true);
  fireEvent.click(start);
  await waitFor(() => expect(startSimulation).toHaveBeenCalledWith(expect.objectContaining({ duration_s: null })));
  fireEvent.click(unlimited);
  expect(duration.value).toBe("42");
  fireEvent.click(start);
  await waitFor(() => expect(startSimulation).toHaveBeenLastCalledWith(expect.objectContaining({ duration_s: 42 })));
});

it("returns to a finite suggestion when changing scenarios after an unlimited run", () => {
  const { scenario, duration } = setup();
  const unlimited = screen.getByLabelText("Run until stopped") as HTMLInputElement;
  fireEvent.click(unlimited);
  fireEvent.change(scenario, { target: { value: "full_trip" } });
  expect(unlimited.checked).toBe(false);
  expect(duration.value).toBe("300");
});

it("waits for the scenario list before enabling a timed run", () => {
  const { duration, start, startSimulation, loadScenarios } = setup(true);
  expect(start.matches(":disabled")).toBe(true);
  fireEvent.submit(duration.form!);
  expect(startSimulation).not.toHaveBeenCalled();
  loadScenarios();
  expect(start.matches(":disabled")).toBe(false);
  expect(duration.value).toBe("75");
});
