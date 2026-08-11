"""Tier 1 impossibility checks — each fires on its planted case and nowhere else."""
from marlow.detection.tier1 import run_tier1


def _flags(world):
    return run_tier1(world.provider_service, world.vintage)


def test_only_planted_tier1_cases_are_flagged(world):
    """Legit providers produce zero Tier 1 flags — the Assumption 4 discipline:
    a small, defensible set, not a flood."""
    flagged = set(_flags(world)["npi"])
    expected = {p.npi for p in world.planted if p.expected_tier1}
    assert flagged == expected


def test_each_tier1_case_fires_its_expected_check(world):
    by_npi = _flags(world).groupby("npi")["check"].apply(set).to_dict()
    for case in world.planted:
        if not case.expected_tier1:
            continue
        assert set(case.expected_tier1) <= by_npi.get(case.npi, set()), \
            f"{case.pattern}: expected {case.expected_tier1}, got {by_npi.get(case.npi)}"


def test_addon_orphan_fires_on_orphan_not_on_coherent_high_utilizer(world, planted):
    by_npi = _flags(world).groupby("npi")["check"].apply(set).to_dict()
    orphan = planted["addon_orphan"].npi
    coherent = planted["volume_outlier_coherent"].npi
    assert "addon_orphan" in by_npi.get(orphan, set())
    # A large coherent program bills plenty of 99458 — but it has 99457, so it
    # is not an orphan. (The strict inversion is a Tier 2 signal now, not Tier 1.)
    assert "addon_orphan" not in by_npi.get(coherent, set())


def test_clinical_time_check_fires_on_impossible_time(world, planted):
    flags = _flags(world)
    npi = planted["clinical_time_impossibility"].npi
    row = flags[(flags["npi"] == npi) & (flags["check"] == "clinical_time_impossibility")]
    assert len(row) == 1
    ev = row.iloc[0]["evidence"]
    # The flag fires because implied minutes exceed the clinical-team ceiling.
    assert ev["implied_minutes"] > ev["ceiling_minutes"]


def test_every_tier1_flag_carries_a_human_explanation(world):
    for _, row in _flags(world).iterrows():
        assert isinstance(row["explanation"], str) and len(row["explanation"]) > 40
        assert isinstance(row["evidence"], dict) and row["evidence"]
