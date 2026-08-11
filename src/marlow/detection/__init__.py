"""Layer 2 — the cohort & outlier engine.

Per-NPI node-level detection: Tier 1 impossibility checks (near-tautological,
self-explaining arithmetic violations) and Tier 2 cohort-relative statistical
outliers, combined by a convergence rule into a per-NPI verdict.

Every flag decomposes into human-readable evidence — no black box (spec §12).
"""
from marlow.detection.config import DetectionConfig
from marlow.detection.pipeline import detect, verdicts
from marlow.detection.tier1 import run_tier1
from marlow.detection.tier2 import run_tier2

__all__ = ["DetectionConfig", "detect", "verdicts", "run_tier1", "run_tier2"]
