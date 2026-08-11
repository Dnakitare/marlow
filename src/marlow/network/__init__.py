"""Layer 3 — reassignment-cluster detection.

The Layer 3 connective edge is SHARES_GROUP_PACID: providers reassigning Medicare
billing rights to the same organisation (Group PAC ID), from public CMS Part B
reassignment data. This replaces the referrer->supplier edge, which Assumption 1
established is not reconstructable from public data (ASSUMPTIONS.md §1).

A cluster is the set of providers under one Group PAC ID. Escalation is governed
by two guards — see `clusters.py` and SPEC §7.
"""
from marlow.network.clusters import (
    Cluster,
    ClusterAssessment,
    assess_cluster,
    build_clusters,
    escalate_clusters,
)
from marlow.network.dossier import render_dossier

__all__ = [
    "Cluster",
    "ClusterAssessment",
    "assess_cluster",
    "build_clusters",
    "escalate_clusters",
    "render_dossier",
]
