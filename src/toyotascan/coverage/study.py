"""Link-only study selections from docs/39. Keys identify sources across editions."""

from . import Catalog, Reference, Scope, Withdrawal

STUDY = Catalog(
    references=(
        Reference(
            operation="dtc",
            feature="P0128",
            scope=Scope(
                market="US",
                make="Toyota",
                model="Camry",
                year=2010,
                powertrain="2AR-FE",
                transmission="6AT",
                module="ECM",
            ),
            source_id="Toyota T-SB-0045-13",
            edition="2013-03-19",
            url="https://static.nhtsa.gov/odi/tsbs/2013/MC-10133790-9999.pdf",
            limitations="Check vehicle applicability, emissions specification and calibration separately.",
        ),
        Reference(
            operation="dtc",
            feature="C1391",
            scope=Scope(
                market="US",
                make="Toyota",
                model="Camry",
                year=2010,
                powertrain="2AZ-FXE",
                module="ECB",
                subtype="69",
            ),
            source_id="Toyota T-SB-0041-14",
            edition="Rev1",
            url="https://static.nhtsa.gov/odi/tsbs/2014/MC-10109482-9999.pdf",
            limitations="Review the brake system identification and all bulletin exclusions with a technician.",
        ),
        Reference(
            operation="dtc",
            feature="P0A80",
            scope=Scope(
                market="US",
                make="Toyota",
                model="Camry",
                year=2010,
                powertrain="2AZ-FXE",
                module="HV",
            ),
            source_id="Toyota T-SB-0012-14",
            edition="2014-02-20",
            url="https://static.nhtsa.gov/odi/tsbs/2014/MC-10131907-9999.pdf",
            limitations="Historical reference only. Withdrawn in 2020.",
        ),
        Reference(
            operation="protocol",
            feature="OBDonUDS",
            scope=Scope(
                market="US",
                make="Ford",
                model="Explorer",
                year=2025,
                powertrain="2.3L",
                test_group="SFMXT02.34K2",
            ),
            source_id="California BAR OBD Test Reference",
            edition="Section D, consulted 2026-12-20",
            url="https://www.bar.ca.gov/obd-test-reference",
            limitations="Study limited to AWD and RWD. Adapter and module support remain untested.",
        ),
    ),
    withdrawals=(
        Withdrawal(
            source_id="Toyota T-SB-0012-14",
            edition="2020-08-11",
            url="https://static.nhtsa.gov/odi/tsbs/2020/MC-10179760-9999.pdf",
        ),
    ),
)
