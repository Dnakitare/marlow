"""Layer 1 — the four assumption inspectors and the catalog resolver."""
import pandas as pd
import pytest

from marlow import schema
from marlow.ingestion import (
    inspect_assumption_1,
    inspect_assumption_2,
    inspect_assumption_3,
    inspect_assumption_4,
)
from marlow.ingestion.catalog import (
    find_datasets,
    parse_catalog,
    pick_distribution,
    resolve_latest,
)

# --------------------------------------------------------------------------
# Assumption inspectors — run against the synthetic harness
# --------------------------------------------------------------------------

def test_assumption_1_passes_when_pairing_is_preserved(world):
    result = inspect_assumption_1(world.dmepos)
    assert result.passed is True
    assert result.details["supplier_column"] is not None


def test_assumption_1_fails_without_a_supplier_column():
    detailed = pd.DataFrame({
        schema.DME_RFR_NPI: ["1234567893"], "HCPCS_Cd": ["K0823"],
        schema.DME_TOT_SRVCS: ["5"], schema.DME_ALLOWED: ["100.0"],
    })
    result = inspect_assumption_1(detailed)
    assert result.passed is False
    assert "SHARES_ADDRESS" in result.recommendation


def test_assumption_1_is_inconclusive_with_a_companion_supplier_file():
    detailed = pd.DataFrame({
        schema.DME_RFR_NPI: ["1234567893"], "HCPCS_Cd": ["K0823"],
        schema.DME_TOT_SRVCS: ["5"], schema.DME_ALLOWED: ["100.0"],
    })
    supplier = pd.DataFrame({schema.DME_SUPLR_NPI: ["9876543210"], "HCPCS_Cd": ["K0823"]})
    result = inspect_assumption_1(detailed, supplier)
    assert result.passed is None


def test_assumption_2_passes_on_synthetic_provider_service(world):
    result = inspect_assumption_2(world.provider_service)
    assert result.passed is True
    assert all(n > 0 for n in result.details["rpm_code_row_counts"].values())


def test_assumption_2_fails_without_beneficiary_counts(world):
    df = world.provider_service.drop(columns=[schema.PS_TOT_BENES])
    result = inspect_assumption_2(df)
    assert result.passed is False


def test_assumption_3_confirms_linkage_across_vintages(dataset):
    result = inspect_assumption_3(dataset.v2022.provider_service,
                                  dataset.v2023.provider_service)
    assert result.passed is True
    assert result.details["persistence_rate"] >= 0.85


def test_assumption_4_yields_a_small_defensible_flag_set(world):
    result = inspect_assumption_4(world.provider_service, vintage=2023)
    assert result.passed is True
    # The three planted Tier 1 impossibility cases fire, and nothing else.
    assert result.details["flagged_npis"] == 3
    assert set(result.details["by_check"]) == {
        "addon_orphan", "clinical_time_impossibility", "device_supply_ceiling"}


# --------------------------------------------------------------------------
# Catalog resolver — pure parsing/selection, no network
# --------------------------------------------------------------------------

_CATALOG_FIXTURE = {
    "dataset": [
        {
            "title": "Medicare Physician & Other Practitioners - by Provider and Service 2022",
            "identifier": "id-2022", "modified": "2024-05-30",
            "distribution": [{"title": "2022 CSV",
                              "downloadURL": "https://data.cms.gov/x/ry24/2022.csv",
                              "mediaType": "text/csv"}],
        },
        {
            "title": "Medicare Physician & Other Practitioners - by Provider and Service 2023",
            "identifier": "id-2023", "modified": "2025-05-30",
            "distribution": [{"title": "2023 CSV",
                              "downloadURL": "https://data.cms.gov/x/ry25/2023.csv",
                              "mediaType": "text/csv"}],
        },
        {"title": "Unrelated Dataset", "identifier": "id-x",
         "modified": "2025-01-01", "distribution": []},
    ]
}


def test_parse_catalog_and_find_datasets_newest_first():
    entries = parse_catalog(_CATALOG_FIXTURE)
    assert len(entries) == 3
    matches = find_datasets(entries, "Physician & Other Practitioners")
    assert len(matches) == 2
    assert matches[0].modified == "2025-05-30"  # newest first


def test_resolve_latest_picks_the_current_distribution():
    entries = parse_catalog(_CATALOG_FIXTURE)
    entry, dist = resolve_latest(entries, "Physician & Other Practitioners", "csv")
    assert entry.identifier == "id-2023"
    assert "2023" in dist.download_url


def test_resolve_latest_raises_rather_than_using_a_stale_url():
    entries = parse_catalog(_CATALOG_FIXTURE)
    with pytest.raises(LookupError):
        resolve_latest(entries, "Nonexistent Dataset")


def test_pick_distribution_matches_csv_media_type():
    entries = parse_catalog(_CATALOG_FIXTURE)
    entry = find_datasets(entries, "Physician")[0]
    assert pick_distribution(entry, "csv").media_type == "text/csv"
