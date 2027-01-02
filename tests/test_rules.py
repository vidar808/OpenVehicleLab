"""B14: contextual rules and the assessment gate."""

import pytest
from pydantic import ValidationError

from toyotascan.analysis.rules import DEFAULT_RULES, RuleDef, RuleEngine, load_rules
from toyotascan.contracts import Finding, HealthAssessment
from toyotascan.recording import ReplaySession, read_session
from toyotascan.session import SimulationSession, run_to_file
from toyotascan.simulator import get_scenario

from .test_scenarios import Capture

RULES = load_rules(DEFAULT_RULES)


def findings(profile, name, duration=None, scans=None):
    cap = Capture()
    sc = get_scenario(name)
    SimulationSession(profile, sc).run(duration or sc.default_duration_s, cap, scans=scans)
    return [f for f in cap.of(Finding)]


def raised(fs, rule):
    return [f for f in fs if f.rule_id == rule and f.state == "raised"]


def test_normal_drive_raises_nothing(profile):
    assert findings(profile, "normal", 120) == []


@pytest.mark.parametrize("scenario,rule", [
    ("cold_start", "coolant.warming"),
    ("overheat", "coolant.high"),
    ("block_deviation", "battery.block_spread"),
    ("sensor_discontinuity", "battery.sensor_step"),
    ("reversed_current", "battery.current_soc_consistency"),
])
def test_each_fault_scenario_raises_its_rule(profile, scenario, rule):
    fs = findings(profile, scenario, 180 if scenario in ("cold_start", "overheat", "reversed_current") else None)
    assert raised(fs, rule), f"{rule} not raised in {scenario}"


def test_synthetic_findings_are_always_gated(profile):
    for name in ("block_deviation", "overheat", "stored_dtcs"):
        for f in findings(profile, name, 120, scans={3.0: ["obd.dtc_stored", "obd.monitor_status"]}):
            assert f.assessment is HealthAssessment.UNKNOWN
            if f.state in ("raised", "updated"):
                assert f.gate_reason and "synthetic" in f.gate_reason


def test_high_coolant_respects_persistence_and_hysteresis(profile):
    fs = findings(profile, "overheat", 180)
    (r,) = raised(fs, "coolant.high")
    assert r.value > 104 and r.t_ns - r.since_ns >= 10e9
    assert "rpm" in r.explanation and r.context["coolant"] is not None


def test_recovering_block_spread_reports_the_clear_condition(profile):
    updates = [f for f in findings(profile, "block_deviation")
               if f.rule_id == "battery.block_spread" and f.state == "updated" and 0.20 <= f.value < 0.30]
    assert updates
    for f in updates:
        assert f"{f.value:g} V" in f.explanation and "below 0.2 V" in f.explanation
        assert "exceeds" not in f.explanation
        assert f.threshold == 0.30 and f.assessment is HealthAssessment.UNKNOWN


@pytest.mark.parametrize("rule_id,trigger,inside,clear_at,expected", [
    ("coolant.high", 105, 102, 99, "below 100 degC"),
    ("coolant.warming", 59, 62, 65, "at 65 degC or higher"),
    ("battery.temperature_spread", 7, 5, 3, "below +4 degC"),
    ("battery.block_spread", 0.4, 0.22, 0.19, "below 0.2 V"),
])
def test_active_rule_between_boundaries(profile, rule_id, trigger, inside, clear_at, expected):
    engine = RuleEngine(RULES, profile.profile_id)
    rule = next(r for r in engine.rules if r.id == rule_id)
    low = rule.kind == "context_state"
    threshold = rule.raise_below if low else rule.raise_above

    def sample(seconds, value):
        met = value < threshold if low else value > threshold
        clear = value >= rule.clear_above if low else value < rule.clear_below
        return engine._evaluate(rule, int(seconds * 1e9), met, value=value, threshold=threshold, clear=clear,
                                context={"rpm": 1000, "lowest": "09", "highest": "TB1", "current": 5, "soc": 60})

    assert not sample(0, threshold)
    raised_now = sample(1, trigger)
    start = 1 + rule.persistence_s
    if rule.persistence_s:
        assert not raised_now
        raised_now = sample(start, trigger)
    assert [f.state for f in raised_now] == ["raised"]
    assert not sample(start + 9, inside)
    for offset, value in [(10, inside), (20, threshold), (30, inside if low else rule.clear_below)]:
        update, = sample(start + offset, value)
        assert update.state == "updated" and update.since_ns == 1_000_000_000
        assert expected in update.explanation
        assert "has stayed above" not in update.explanation and "exceeds" not in update.explanation
        assert "below the illustrative" not in update.explanation
    cleared, = sample(start + 31, clear_at)
    assert cleared.state == "cleared"


def test_missing_block_never_feeds_spread(profile):
    # Block 15 missing: no complete sweep, so no spread conclusion at all.
    assert not raised(findings(profile, "missing_block_15"), "battery.block_spread")


def test_stale_input_turns_active_finding_unknown(profile):
    eng = RuleEngine(RULES, profile.profile_id)
    cap = Capture()
    s = SimulationSession(profile, get_scenario("cold_start"))
    s.run(15, cap)
    active = [f for f in cap.of(Finding) if f.rule_id == "coolant.warming"]
    assert active[0].state == "raised"
    from toyotascan.contracts import SessionEvent
    last = cap.of(SessionEvent)[-1]
    ev = last.model_copy(update={"kind": "signal_stale", "signal_id": "engine.coolant_temperature",
                                 "monotonic_ns": 16_000_000_000, "detail": "test"})
    for r in cap.records:
        if getattr(r, "kind", None) not in ("epoch_closed", "session_stopped"):
            eng.observe(r)
    out = eng.observe(ev)
    assert [f.state for f in out] == ["unknown"]
    assert out[0].assessment is HealthAssessment.UNKNOWN


def test_vehicle_reported_dtc_and_mil(profile):
    fs = findings(profile, "stored_dtcs", 20, scans={3.0: ["obd.dtc_stored", "obd.monitor_status"]})
    (d,) = raised(fs, "dtc.stored")
    assert d.basis == "vehicle_reported" and "P0128" in d.explanation
    (m,) = raised(fs, "mil.on")
    assert m.proposed is HealthAssessment.CRITICAL and m.assessment is HealthAssessment.UNKNOWN


def test_replay_reevaluates_rules_identically(profile, tmp_path):
    path = tmp_path / "s.jsonl.gz"
    run_to_file(profile, get_scenario("block_deviation"), path, duration_s=60)
    rec = read_session(path)
    recorded = [f.model_dump(exclude={"provenance"}) for f in rec.of_type(Finding)]
    got = []
    ReplaySession(rec, profile, rules=RuleEngine(RULES, profile.profile_id)).run([got.append])
    again = [f.model_dump(exclude={"provenance"}) for f in got if isinstance(f, Finding)]
    assert recorded and again == recorded


def test_rule_definitions_require_hysteresis():
    with pytest.raises(ValidationError):
        RuleDef(id="x.y", version="1", title="t", kind="threshold", basis="illustrative", source="s",
                signals=("a",), severity="advisory", raise_above=10, clear_below=12, explanation="e")


def test_illustrative_basis_can_never_carry_an_assessment():
    with pytest.raises(ValidationError):
        Finding(rule_id="x", rule_version="1", title="t", state="raised", proposed=HealthAssessment.ADVISORY,
                assessment=HealthAssessment.ADVISORY, basis="illustrative", explanation="e", since_ns=0, t_ns=0, epoch=1)


def test_rule_set_hash_is_stable():
    assert RULES.hash == load_rules(DEFAULT_RULES).hash and RULES.hash.startswith("sha256:")
