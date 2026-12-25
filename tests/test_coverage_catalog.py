"""Research candidates are narrower than vehicle or adapter support."""

import json

import pytest
from pydantic import ValidationError

from toyotascan.coverage import Catalog, Query, Reference, Scope
from toyotascan.coverage.__main__ import main
from toyotascan.coverage.study import STUDY

CAMRY = dict(market="US", make="Toyota", model="Camry", year=2010)
GAS = dict(**CAMRY, powertrain="2AR-FE", transmission="6AT", module="ECM")
HYBRID = dict(**CAMRY, powertrain="2AZ-FXE")
FORD = dict(
    market="US",
    make="Ford",
    model="Explorer",
    year=2025,
    powertrain="2.3L",
    test_group="SFMXT02.34K2",
)


def lookup(feature="P0128", scope=GAS, *, operation="dtc", catalog=STUDY, synthetic=False):
    return catalog.lookup(
        Query(operation=operation, feature=feature, scope=Scope(**scope), synthetic=synthetic)
    )


def test_gas_candidate_is_only_a_link_and_does_not_verify_calibration():
    result = lookup(scope=dict(GAS, calibration="unreviewed"))
    assert result.status == "candidate"
    (row,) = result.assessments
    assert row.disposition == "matched"
    assert row.unchecked == ("calibration",)
    assert row.reference.source_id == "Toyota T-SB-0045-13"
    assert row.reference.rights == "link-only"
    assert row.reference.edition == "2013-03-19"
    assert "calibration" in row.reference.limitations


@pytest.mark.parametrize(
    "key, wrong",
    [
        ("market", "CA"),
        ("make", "Ford"),
        ("model", "Camry Hybrid"),
        ("year", 2011),
        ("powertrain", "2AZ-FXE"),
        ("module", "HV"),
        ("transmission", "manual"),
    ],
)
def test_no_inheritance_across_variants_or_partial_identification(key, wrong):
    result = lookup(scope={**GAS, key: wrong})
    assert result.status == "unknown"
    assert result.assessments[0].mismatched == (key,)
    partial = lookup(scope={k: v for k, v in GAS.items() if k != key})
    assert partial.status == "incomplete"
    assert partial.assessments[0].missing == (key,)


def test_brake_reference_requires_module_and_exact_subtype():
    assert lookup("C1391", HYBRID).assessments[0].missing == ("module", "subtype")
    brake = dict(HYBRID, module="ECB", subtype="69")
    assert lookup("C1391", brake).status == "candidate"
    assert lookup("C1391", dict(brake, subtype="70")).status == "unknown"
    assert lookup("C1391", dict(brake, module="ECM")).status == "unknown"
    assert lookup("C1391", dict(GAS, module="ECB", subtype="69")).status == "unknown"


def test_ford_protocol_does_not_imply_dtc_coverage():
    assert lookup("OBDonUDS", FORD, operation="protocol").status == "candidate"
    wrong = dict(FORD, test_group="SFMXT02.02Y3")
    result = lookup("OBDonUDS", wrong, operation="protocol")
    assert result.status == "unknown"
    assert result.assessments[0].mismatched == ("test_group",)
    assert lookup("P0128", FORD).status == "unknown"
    assert not lookup("P0128", GAS, operation="protocol").assessments


@pytest.mark.parametrize("feature", ["P0171", "B1A80"])
def test_unindexed_code_stays_unknown(feature):
    result = lookup(feature, {})
    assert result.status == "unknown" and not result.assessments


def test_even_an_exact_synthetic_example_cannot_select_a_vehicle_reference():
    result = lookup(synthetic=True)
    assert result.status == "synthetic" and not result.assessments


def test_withdrawn_reference_retains_its_original_vehicle_scope():
    result = lookup("P0A80", dict(HYBRID, module="HV"))
    assert result.status == "unknown"
    (row,) = result.assessments
    assert row.disposition == "withdrawn"
    assert not row.missing and not row.mismatched and not row.unchecked
    assert row.reference.source_id == row.withdrawal.source_id == "Toyota T-SB-0012-14"
    assert row.reference.edition == "2014-02-20"
    assert row.reference.url.endswith("MC-10131907-9999.pdf")
    assert row.withdrawal.edition == "2020-08-11"
    assert row.withdrawal.url.endswith("MC-10179760-9999.pdf")


@pytest.mark.parametrize(
    "key, other",
    [
        ("market", "CA"),
        ("make", "Ford"),
        ("model", "Explorer"),
        ("year", 2009),
        ("powertrain", "2AR-FE"),
        ("module", "ECM"),
    ],
)
def test_withdrawal_keeps_mismatched_and_missing_fields_visible(key, other):
    original = dict(HYBRID, module="HV")
    wrong = lookup("P0A80", {**original, key: other})
    partial = lookup("P0A80", {k: v for k, v in original.items() if k != key})
    for result in (wrong, partial):
        assert result.status == "unknown"
        (row,) = result.assessments
        assert row.disposition == "withdrawn"
        assert row.withdrawal.source_id == row.reference.source_id
    assert wrong.assessments[0].mismatched == (key,)
    assert not wrong.assessments[0].missing
    assert partial.assessments[0].missing == (key,)
    assert not partial.assessments[0].mismatched


def test_later_copy_cannot_revive_an_obsolete_bulletin():
    old = next(ref for ref in STUDY.references if ref.feature == "P0A80")
    copy = old.model_copy(update={"edition": "later download"})
    catalog = Catalog(references=(old, copy), withdrawals=STUDY.withdrawals)
    result = lookup("P0A80", dict(HYBRID, module="HV"), catalog=catalog)
    assert result.status == "unknown"
    assert len(result.assessments) == 2
    for row in result.assessments:
        assert row.disposition == "withdrawn"
        assert row.withdrawal.source_id == "Toyota T-SB-0012-14"
        assert row.withdrawal.url.endswith("MC-10179760-9999.pdf")


def test_competing_and_partially_scoped_sources_do_not_resolve_by_order():
    original = next(r for r in STUDY.references if r.feature == "P0128")
    second = original.model_copy(
        update={"source_id": "test source", "scope": Scope(**GAS, calibration="A")}
    )
    for order in ((original, second), (second, original)):
        catalog = Catalog(references=order)
        assert lookup(catalog=catalog).status == "incomplete"
        assert lookup(catalog=catalog, scope=dict(GAS, calibration="A")).status == "ambiguous"
        assert lookup(catalog=catalog, scope=dict(GAS, calibration="B")).status == "candidate"


def test_reject_dangling_or_duplicate_catalog_entries():
    with pytest.raises(ValidationError, match="historical"):
        Catalog(references=(), withdrawals=STUDY.withdrawals)
    with pytest.raises(ValidationError, match="Duplicate reference"):
        Catalog(references=STUDY.references * 2)
    with pytest.raises(ValidationError, match="Duplicate withdrawal"):
        Catalog(references=STUDY.references, withdrawals=STUDY.withdrawals * 2)
    data = next(r for r in STUDY.references if r.feature == "P0128").model_dump()
    with pytest.raises(ValidationError, match="specific vehicle"):
        Reference(**dict(data, scope=CAMRY))
    with pytest.raises(ValidationError):
        Reference(**dict(data, url="file:///local"))


@pytest.mark.parametrize(
    "scope",
    [
        dict(year=True),
        dict(year="2010"),
        dict(module=" "),
        dict(year=0),
        dict(vin="invalid"),
        dict(command="invalid"),
    ],
)
def test_malformed_scope_is_rejected(scope):
    with pytest.raises(ValidationError):
        Scope(**scope)


def test_cli_lists_withdrawals_and_checks_hyphenated_fields(capsys):
    main(["list"])
    data = json.loads(capsys.readouterr().out)
    assert data["withdrawals"][0]["source_id"] == "Toyota T-SB-0012-14"
    main(
        "check protocol OBDonUDS --year 2025 --market US --make Ford --model Explorer "
        "--powertrain 2.3L --test-group SFMXT02.34K2".split()
    )
    assert json.loads(capsys.readouterr().out)["status"] == "candidate"


@pytest.mark.parametrize(
    "args",
    [
        "dtc P0128 --year 2011 --year 2010",
        "dtc P4123",
        "dtc C1391/69",
        "dtc p0128",
        "clear P0128",
        "protocol OBDonUDS --subtype 69",
    ],
)
def test_invalid_cli_queries_do_not_emit_results(args, capsys):
    with pytest.raises(SystemExit) as error:
        main(["check", *args.split()])
    assert error.value.code == 2
    assert not capsys.readouterr().out
