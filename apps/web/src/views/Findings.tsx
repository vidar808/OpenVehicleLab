import { useApp, useLive } from "../context";
import { localizeText, seconds } from "../format";
import { Badge, Panel } from "../components/ui";
import { activeExamples, findingArea, isExample, isRaised } from "../store";
import type { FindingRec } from "../api";

const TONE: Record<string, "red" | "amber" | "blue" | "muted"> = { critical: "red", advisory: "amber", warming: "blue" };

// An updated result can still be active between its trigger and clear levels.
// Show the observation and reference without asserting that it still exceeds it.
function observation(f: FindingRec, temp: "C" | "F") {
  const c = f.context ?? {};
  if (isRaised(f) && f.value != null && f.threshold != null) {
    const v = f.value, limit = f.threshold;
    if (f.rule_id === "battery.block_spread" && f.unit === "V") {
      const low = c.lowest == null ? "" : ` · lowest block ${c.lowest}`;
      const current = c.current == null ? "" : ` · ${c.current} A`;
      const soc = c.soc == null ? "" : ` · ${c.soc}% charge`;
      return `${v.toFixed(3)} V spread · reference ${limit.toFixed(2)} V${low}${current}${soc}`;
    }
    if (f.unit === "degC") {
      const delta = f.rule_id === "battery.sensor_step" || f.rule_id === "battery.temperature_spread";
      const degrees = (n: number) => temp === "C" ? n : n * 1.8 + (delta ? 0 : 32);
      const value = `${degrees(v).toFixed(1)} °${temp}`;
      const reference = `reference ${Number(degrees(limit).toFixed(2))} °${temp}`;
      if (f.rule_id === "battery.sensor_step") {
        return `${c.channel ?? "Sensor"} changed by ${v > 0 ? "+" : ""}${value} · ${reference}`;
      }
      if (f.rule_id === "battery.temperature_spread") {
        return `${value} difference · ${reference} · highest ${c.highest ?? "unknown"}`;
      }
      if (f.rule_id.startsWith("coolant.")) {
        return `${value} · ${reference}${c.rpm == null ? "" : ` · ${c.rpm} rpm`}`;
      }
    }
  }
  return localizeText(f.explanation, { temp });
}

function ExampleResult({ f, temp }: { f: FindingRec; temp: "C" | "F" }) {
  const { settings } = useApp();
  const basis = f.basis === "illustrative" ? "illustrative threshold (not a manufacturer limit)"
    : f.basis === "user" ? "user reference" : "observed reference";
  return (
    <>
      <div className="notice-detail">{observation(f, temp)}</div>
      <div className="notice-basis">
        Basis: {basis} · Rule v{f.rule_version} · Session time {seconds(f.t_ns)} · Started {seconds(f.since_ns)}
        {settings.engineering && <> · {f.rule_id}</>}
      </div>
      <div className="notice-basis">Assessment withheld{f.gate_reason && <>: {f.gate_reason}</>}</div>
    </>
  );
}

export function ExampleLimits() {
  const { settings, goTo } = useApp();
  const st = useLive();
  const examples = activeExamples(st);
  if (!examples.length) return null;
  return (
    <Panel title="Example limits" sub="Latest rule observations. Examples cannot diagnose a fault.">
      <ul className="example-limits" aria-label="Example rule results">
        {examples.map(f => {
          const area = findingArea(f);
          return (
            <li key={f.rule_id} className="notice" data-tone="muted">
              <div className="notice-row">
                <div>
                  <div className="notice-title">{f.title}</div>
                  <ExampleResult f={f} temp={settings.temp} />
                </div>
                {area !== "overview" && (
                  <button type="button" className="text-button" aria-label={`View ${area} for ${f.title}`}
                          onClick={() => goTo(area)}>View {area}</button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

/** Findings for rule ids with the given prefixes, with full context. */
export function FindingsPanel({ prefixes, title = "Findings" }: { prefixes: string[]; title?: string }) {
  const { settings } = useApp();
  const st = useLive();
  const list = Object.values(st.findings).filter((f) => prefixes.some((p) => f.rule_id.startsWith(p)))
    .sort((a, b) => b.t_ns - a.t_ns);
  return (
    <Panel title={title} sub="The latest result of each rule. Example limits cannot establish vehicle health.">
      {!list.length ? <p className="muted">No rule in this area has raised anything this session.</p> : (
        <ul className="findings">
          {list.map((f) => <FindingRow key={f.rule_id} f={f} engineering={settings.engineering} temp={settings.temp} />)}
        </ul>
      )}
    </Panel>
  );
}

function FindingRow({ f, engineering, temp }: { f: FindingRec; engineering: boolean; temp: "C" | "F" }) {
  const active = isRaised(f);
  const example = isExample(f);
  const state = active ? "Example" : f.state === "cleared" ? "Cleared" : "No current conclusion";
  return (
    <li className="finding" data-active={active}>
      <div className="finding-head">
        <strong>{f.title}</strong>
        <span className="finding-badges">
          {active && !example ? <Badge tone={TONE[f.proposed] ?? "muted"}>Proposed: {f.proposed}</Badge>
            : <Badge tone="muted">{state}</Badge>}
          <Badge tone="muted">Assessment: {example ? "unknown" : f.assessment}</Badge>
        </span>
      </div>
      {example ? <ExampleResult f={f} temp={temp} /> : (
        <>
          <p>{localizeText(f.explanation, { temp })}</p>
          <div className="finding-meta">
            Basis: <strong>{f.basis.replace("_", " ")}</strong>
            {f.gate_reason && <> · Why unknown: {f.gate_reason}</>}
            {" · "}since {seconds(f.since_ns)}{engineering && <> · rule {f.rule_id} v{f.rule_version}</>}
          </div>
        </>
      )}
      {engineering && f.context && Object.keys(f.context).length > 0 && (
        <div className="finding-eng">Context: {Object.entries(f.context).map(([k, v]) => `${k}=${v ?? "—"}`).join(", ")}</div>
      )}
    </li>
  );
}
