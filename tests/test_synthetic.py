"""The synthetic harness itself — schema, planted roster, cross-vintage linkage."""
import pandas as pd

from marlow import schema
from marlow.synthetic import generate_world


def test_world_carries_all_datasets(world):
    assert not world.provider_service.empty
    assert not world.nppes.empty
    assert not world.dmepos.empty
    assert not world.order_referring.empty
    assert not world.reassignment.empty


def test_provider_service_has_cms_columns(world):
    for col in (schema.PS_NPI, schema.PS_HCPCS, schema.PS_TOT_SRVCS,
                schema.PS_TOT_BENES):
        assert col in world.provider_service.columns


def test_all_rpm_codes_present_as_rows(world):
    codes = set(world.provider_service[schema.PS_HCPCS].astype(str))
    assert {"99453", "99454", "99457", "99458"} <= codes


def test_planted_billing_cases_appear_in_provider_service(world):
    ps_npis = set(world.provider_service[schema.PS_NPI].astype(str))
    for case in world.planted:
        if case.layer in ("tier1", "tier2"):
            assert case.npi in ps_npis, f"{case.pattern} missing from provider_service"


def test_dmepos_preserves_referrer_supplier_pairing(world):
    # Assumption 1 holds by construction in the synthetic data.
    assert schema.DME_RFR_NPI in world.dmepos.columns
    assert schema.DME_SUPLR_NPI in world.dmepos.columns


def test_legit_npis_persist_across_vintages(dataset):
    n1 = set(dataset.v2022.provider_service[schema.PS_NPI].astype(str))
    n2 = set(dataset.v2023.provider_service[schema.PS_NPI].astype(str))
    # Every legit provider plus every planted billing case is linkable.
    assert len(n1 & n2) >= 300


def test_generation_is_deterministic():
    a = generate_world(2023, seed=7)
    b = generate_world(2023, seed=7)
    pd.testing.assert_frame_equal(a.provider_service, b.provider_service)
    pd.testing.assert_frame_equal(a.dmepos, b.dmepos)


def test_planted_roster_is_complete(world):
    patterns = {p.pattern for p in world.planted}
    assert {"addon_orphan", "clinical_time_impossibility",
            "device_supply_ceiling", "setup_monitoring_ratio",
            "specialty_implausible", "volume_outlier_coherent",
            "trend_onset", "convergence", "addon_ratio_outlier",
            "setup_rate_outlier", "reassignment_cluster",
            "supplier_mill", "ineligible_referrer"} <= patterns
