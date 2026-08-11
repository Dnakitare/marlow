"""Layer 3 — reassignment clusters and the two escalation guards."""
from marlow import schema
from marlow.detection.config import DetectionConfig
from marlow.detection.tier1 import run_tier1
from marlow.network import (
    Cluster,
    assess_cluster,
    build_clusters,
    escalate_clusters,
    render_dossier,
)
from marlow.network.dossier import MemberEvidence


# --------------------------------------------------------------------------
# Integration — the synthetic world
# --------------------------------------------------------------------------

def test_synthetic_slice_escalates_only_the_planted_fraud_cluster(world, planted):
    flags = run_tier1(world.provider_service, world.vintage)
    flagged = set(flags["npi"])
    universe = world.provider_service[schema.PS_NPI].nunique()
    base_rate = len(flagged) / universe

    clusters = build_clusters(world.reassignment, flagged)
    assessments = escalate_clusters(clusters, base_rate)
    escalated = [a for a in assessments if a.status == "case_candidate"]

    assert len(escalated) == 1
    assert escalated[0].cluster.group_pac_id == planted["reassignment_cluster"].npi
    # The three Tier 1 impossibility cases sit in that one billing group.
    assert escalated[0].cluster.flagged_count == 3


def test_benign_mso_is_not_escalated(world):
    """The planted 150-provider MSO has zero impossibility members — Guard B
    leaves it alone; cluster size never escalates anything."""
    flagged = set(run_tier1(world.provider_service, world.vintage)["npi"])
    clusters = build_clusters(world.reassignment, flagged)
    # The MSO has no flagged members, so build_clusters never even surfaces it.
    assert all(c.flagged_count >= 1 for c in clusters)
    assert all(c.group_size < 100 for c in clusters)  # only the small fraud group


# --------------------------------------------------------------------------
# The guards — unit tests with hand-built clusters
# --------------------------------------------------------------------------

def test_guard_b_tight_small_cluster_escalates():
    c = Cluster("111", "Beacon Care Billing", 21,
                tuple(f"npi{i}" for i in range(6)))
    a = assess_cluster(c, base_rate=0.007)
    assert a.status == "case_candidate"


def test_guard_a_suppresses_a_large_mso_with_base_rate_flags():
    """A 2,000-provider MSO with 14 flagged — exactly the base rate. Guard B
    passes (14 >= 3) but Guard A must hold it back: no statistical excess."""
    mso = Cluster("999", "Statewide Practice Mgmt", 2000,
                  tuple(f"npi{i}" for i in range(14)))
    a = assess_cluster(mso, base_rate=0.007)
    assert a.status == "lead"
    assert "base rate" in a.basis


def test_guard_b_below_floor_is_a_lead_not_a_case():
    c = Cluster("222", "Small Group", 10, ("npiA", "npiB"))  # 2 flagged, floor 3
    a = assess_cluster(c, base_rate=0.007)
    assert a.status == "lead"


def test_guard_a_allowlist_clears_a_cluster():
    c = Cluster("333", "Cleared Billing Co", 21,
                tuple(f"npi{i}" for i in range(6)))
    cfg = DetectionConfig(benign_group_pacids=frozenset({"333"}))
    a = assess_cluster(c, base_rate=0.007, config=cfg)
    assert a.status == "cleared"


def test_escalation_never_keys_on_cluster_size():
    """Same flagged count, very different group sizes: the small group is a
    case, the huge group is not — escalation tracks excess, never size."""
    small = Cluster("a", "", 12, tuple(f"s{i}" for i in range(5)))
    huge = Cluster("b", "", 5000, tuple(f"h{i}" for i in range(5)))
    assert assess_cluster(small, base_rate=0.007).status == "case_candidate"
    assert assess_cluster(huge, base_rate=0.007).status != "case_candidate"


# --------------------------------------------------------------------------
# Dossier
# --------------------------------------------------------------------------

def test_render_dossier_is_a_framed_candidate_for_review():
    c = Cluster("8800000001", "Beacon Care Billing LLC", 21,
                ("1003", "1004", "1005", "1006"))
    a = assess_cluster(c, base_rate=0.007)
    members = [
        MemberEvidence(npi=n, specialty="Internal Medicine",
                       flags=(("clinical_time_impossibility",
                               "Implied minutes exceed the ceiling by 6x."),),
                       estimated_allowed=250_000.0)
        for n in c.flagged_members
    ]
    text = render_dossier(a, members, vintage=2024, base_rate=0.007)
    assert "CANDIDATE FOR REVIEW" in text
    assert "DISCLAIMER" in text
    assert "8800000001" in text
    assert "Guard A" in text and "Guard B" in text
