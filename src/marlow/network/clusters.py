"""Reassignment clusters and the two escalation guards (SPEC §7).

A cluster is the set of providers reassigning Medicare billing to one Group PAC
ID. The connective edge is validated real signal — impossibility-flagged
providers cluster ~17x above chance (FINDINGS_EDGES.md).

The most defamation-exposed false positive this engine can produce is calling a
legitimate billing company or MSO a fraud network. Two guards exist for exactly
that reason:

  Guard B — node-flag convergence (the spine). A cluster escalates ONLY when at
    least N members carry Tier 1 impossibility flags. The impossibilities are
    the case; the cluster is corroboration. Topology / density / size never
    escalate anything.

  Guard A — billing-company / MSO guard. A large legitimate billing org
    accumulates Tier 1 flags simply at the population base rate, so a raw count
    is not enough: escalation also requires the flagged count to be a
    statistical *excess* over what that group's size would produce by chance
    (Poisson upper tail). Plus a known-benign Group PAC ID allowlist. Cluster
    size is never itself a flag — a bigger group needs proportionally more
    flagged members, not fewer.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from marlow import schema
from marlow.detection.config import DetectionConfig


@dataclass(frozen=True)
class Cluster:
    """Providers reassigning billing to one Group PAC ID."""

    group_pac_id: str
    group_name: str
    group_size: int                      # total providers reassigning to the group
    flagged_members: tuple[str, ...]     # member NPIs carrying Tier 1 flags

    @property
    def flagged_count(self) -> int:
        return len(self.flagged_members)

    @property
    def flagged_fraction(self) -> float:
        return self.flagged_count / self.group_size if self.group_size else 0.0


@dataclass(frozen=True)
class ClusterAssessment:
    """The verdict on one cluster after both guards."""

    cluster: Cluster
    status: str               # 'case_candidate' | 'lead' | 'cleared'
    expected_flagged: float   # flagged members expected at the base rate
    p_value: float            # Poisson upper-tail: chance of >= observed
    mso_scale: bool           # group is MSO-scale (size annotation)
    basis: str


def build_clusters(reassignment: pd.DataFrame,
                   flagged_npis: set[str]) -> list[Cluster]:
    """Group flagged providers by the Group PAC ID they reassign billing to.

    Only clusters containing at least one flagged provider are returned — the
    rest cannot escalate (Guard B) and are not worth materialising.
    """
    npi_c, grp_c = schema.REASGN_NPI, schema.REASGN_GROUP_PACID
    name_c, size_c = schema.REASGN_GROUP_NAME, schema.REASGN_GROUP_SIZE

    df = reassignment.copy()
    df[npi_c] = df[npi_c].astype(str)
    df[grp_c] = df[grp_c].astype(str)
    flagged_rows = df[df[npi_c].isin(set(flagged_npis))]

    clusters: list[Cluster] = []
    for gid, g in flagged_rows.groupby(grp_c):
        members = tuple(sorted(set(g[npi_c])))
        size = 0
        if size_c in g.columns:
            size = int(pd.to_numeric(g[size_c], errors="coerce").max() or 0)
        name = ""
        if name_c in g.columns and len(g):
            name = str(g[name_c].iloc[0] or "")
        clusters.append(Cluster(
            group_pac_id=str(gid), group_name=name,
            group_size=max(size, len(members)), flagged_members=members))
    return clusters


def _poisson_sf(k: int, lam: float) -> float:
    """P(X >= k) for Poisson(lam) — the chance of >= k flagged members by base rate."""
    if k <= 0:
        return 1.0
    cdf = sum(math.exp(-lam) * lam ** i / math.factorial(i) for i in range(k))
    return max(0.0, min(1.0, 1.0 - cdf))


def assess_cluster(cluster: Cluster, base_rate: float,
                   config: DetectionConfig | None = None) -> ClusterAssessment:
    """Apply Guard A and Guard B to one cluster.

    `base_rate` is the population probability that a time-code biller carries a
    Tier 1 impossibility flag — the chance level Guard A measures excess against.
    """
    config = config or DetectionConfig()
    expected = cluster.group_size * base_rate
    p_value = _poisson_sf(cluster.flagged_count, expected)
    mso_scale = cluster.group_size >= config.mso_size_threshold

    # Guard A — allowlist.
    if cluster.group_pac_id in config.benign_group_pacids:
        return ClusterAssessment(cluster, "cleared", expected, p_value, mso_scale,
                                 "on the known-benign Group PAC ID allowlist")

    guard_b = cluster.flagged_count >= config.cluster_min_flagged   # the spine
    guard_a = p_value <= config.cluster_pvalue_max                  # excess over base rate

    if guard_b and guard_a:
        ratio = cluster.flagged_count / expected if expected else float("inf")
        return ClusterAssessment(
            cluster, "case_candidate", expected, p_value, mso_scale,
            f"{cluster.flagged_count} of {cluster.group_size} providers under this "
            f"Group PAC ID carry Tier 1 impossibility flags — {ratio:.0f}x the "
            f"{expected:.2f} expected at the {base_rate:.3%} population base rate "
            f"(Poisson p={p_value:.1e}). Guard B (node-flag convergence) and "
            f"Guard A (excess over chance) both pass.")

    if not guard_b:
        basis = (f"only {cluster.flagged_count} member(s) carry Tier 1 flags "
                 f"(< {config.cluster_min_flagged} required) — below the "
                 f"node-flag convergence floor; a lead, not a case.")
    else:
        basis = (f"{cluster.flagged_count} flagged members, but Poisson "
                 f"p={p_value:.2f} > {config.cluster_pvalue_max}: consistent with "
                 f"the base rate for a group of {cluster.group_size} "
                 f"({'MSO-scale' if mso_scale else 'large'} billing org, not a "
                 f"network). Guard A holds it back.")
    return ClusterAssessment(cluster, "lead", expected, p_value, mso_scale, basis)


def escalate_clusters(clusters: list[Cluster], base_rate: float,
                      config: DetectionConfig | None = None) -> list[ClusterAssessment]:
    """Assess every cluster; return assessments sorted strongest-first."""
    config = config or DetectionConfig()
    assessments = [assess_cluster(c, base_rate, config) for c in clusters]
    rank = {"case_candidate": 0, "lead": 1, "cleared": 2}
    return sorted(assessments,
                  key=lambda a: (rank[a.status], a.p_value, -a.cluster.flagged_count))
