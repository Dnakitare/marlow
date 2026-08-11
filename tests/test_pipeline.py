"""The Layer 2 pipeline — convergence, the legit-high-utilizer guard, verdicts."""
from marlow.detection import detect


def test_case_candidates_are_exactly_the_planted_escalating_cases(dataset):
    """Precision over volume: the engine escalates every planted fraud case that
    should escalate, and nothing else — no legit provider becomes a candidate."""
    result = detect(dataset.v2023, prior_world=dataset.v2022)
    candidates = set(result.case_candidates()["npi"])
    # Layer 3 plants (reassignment clusters) are not Layer 2 NPI verdicts.
    expected = {p.npi for p in dataset.v2023.planted
                if p.should_escalate and p.layer != "network"}
    assert candidates == expected


def test_every_planted_verdict_matches_its_label(dataset):
    result = detect(dataset.v2023, prior_world=dataset.v2022)
    verdict_by = {r.npi: r for r in result.verdicts.itertuples()}
    for case in dataset.v2023.planted:
        if case.layer in ("graph", "network"):
            continue
        v = verdict_by.get(case.npi)
        assert v is not None, f"{case.pattern} produced no verdict"
        assert (v.status == "case_candidate") == case.should_escalate, \
            f"{case.pattern}: status {v.status}, expected escalate={case.should_escalate}"
        if case.escalate_basis:
            assert case.escalate_basis in v.basis, \
                f"{case.pattern}: basis '{v.basis}' missing '{case.escalate_basis}'"


def test_coherent_high_utilizer_is_held_as_a_lead_not_escalated(dataset):
    """Volume alone is never the flag. A genuinely large but coherent program is
    a cohort outlier yet must NOT escalate — the legit-high-utilizer guard."""
    result = detect(dataset.v2023, prior_world=dataset.v2022)
    p6 = next(p for p in dataset.v2023.planted
              if p.pattern == "volume_outlier_coherent")
    v = next(r for r in result.verdicts.itertuples() if r.npi == p6.npi)
    assert v.status == "lead"
    assert "volume" in v.tier2_dimensions
    assert "guard applied" in v.basis


def test_ineligible_referrer_is_a_hard_flag_case_candidate(dataset):
    result = detect(dataset.v2023, prior_world=dataset.v2022)
    p10 = next(p for p in dataset.v2023.planted
               if p.pattern == "ineligible_referrer")
    assert p10.npi in set(result.hard["npi"])
    v = next(r for r in result.verdicts.itertuples() if r.npi == p10.npi)
    assert v.status == "case_candidate"


def test_tier1_cases_escalate_on_their_own(dataset):
    result = detect(dataset.v2023, prior_world=dataset.v2022)
    verdict_by = {r.npi: r for r in result.verdicts.itertuples()}
    for case in dataset.v2023.planted:
        if not case.expected_tier1:
            continue
        assert verdict_by[case.npi].status == "case_candidate"
        assert "Tier 1 impossibility" in verdict_by[case.npi].basis
