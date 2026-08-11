"""Tier 2 — robust statistics, cohort outliers, specialty prior, trend."""
import pandas as pd

from marlow.detection.tier2 import robust_zscore, run_tier2


def test_robust_zscore_flags_the_tail_and_resists_zero_dispersion():
    # A heavy tail: the outlier gets a large robust z.
    s = pd.Series([1, 2, 3, 4, 5, 6, 7, 8, 9, 100])
    z = robust_zscore(s)
    assert z.iloc[-1] > 10
    assert abs(z.iloc[4]) < 3

    # No dispersion (MAD == 0) -> all zero, never a divide-by-zero.
    flat = pd.Series([10, 10, 10, 10, 10, 999])
    assert (robust_zscore(flat) == 0).all()


def test_volume_outliers_include_planted_and_stay_precise(world):
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    volume = set(flags[flags["check"] == "volume"]["npi"])
    planted_volume = {p.npi for p in world.planted if "volume" in p.expected_tier2}
    assert planted_volume <= volume
    # Robust statistics keep this small — no flood of legit large practices.
    assert len(volume) <= 20


def test_specialty_prior_flags_only_the_implausible_specialty(world, planted):
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    spec = set(flags[flags["check"] == "specialty_implausible"]["npi"])
    assert spec == {planted["specialty_implausible"].npi}


def test_addon_ratio_outlier_is_flagged(world, planted):
    """The demoted inversion check, now a Tier 2 cohort-relative ratio outlier."""
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    addon = set(flags[flags["check"] == "addon_ratio"]["npi"])
    assert planted["addon_ratio_outlier"].npi in addon
    # Robust statistics keep it precise — no flood of normal high-add-on billers.
    assert len(addon) <= 20


def test_setup_rate_outlier_is_flagged(world, planted):
    """The demoted 99453 device-supply check, now a Tier 2 absolute-threshold lead."""
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    setup = set(flags[flags["check"] == "setup_rate"]["npi"])
    assert setup == {planted["setup_rate_outlier"].npi}


def test_setup_monitoring_outlier_is_flagged(world, planted):
    """The demoted setup/monitoring check, now a Tier 2 lead."""
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    sm = set(flags[flags["check"] == "setup_monitoring_ratio"]["npi"])
    assert planted["setup_monitoring_ratio"].npi in sm


def test_trend_separates_onset_from_growth(dataset):
    flags = run_tier2(
        dataset.v2023.provider_service, dataset.v2023.nppes, 2023,
        prior_provider_service=dataset.v2022.provider_service,
    )
    onset = set(flags[flags["check"] == "trend_onset"]["npi"])
    growth = set(flags[flags["check"] == "trend_growth"]["npi"])
    by_pattern = {p.pattern: p for p in dataset.v2023.planted}
    # P7: near-zero -> at scale is an onset; P8: 5x from a real base is growth.
    assert by_pattern["trend_onset"].npi in onset
    assert by_pattern["convergence"].npi in growth
    assert by_pattern["trend_onset"].npi not in growth


def test_trend_is_skipped_without_a_prior_vintage(world):
    flags = run_tier2(world.provider_service, world.nppes, world.vintage)
    assert flags[flags["check"].isin(["trend_onset", "trend_growth"])].empty
