"""Tunable thresholds for the detection layer.

Every number a check uses to decide "impossible" or "outlier" lives here, so a
dossier can cite the exact configuration it was scored under and a reviewer can
re-run with different assumptions. Defaults are deliberately conservative —
precision over volume (spec §12).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DetectionConfig:
    # --- Tier 1: add-on orphan -------------------------------------------
    # 99458 is an add-on to 99457; a 99458 with zero 99457 is a structural
    # impossibility (an add-on with no primary). The strict inversion
    # 99458 > 99457 is NOT impossible — 99458 is billable in unlimited
    # increments per patient-month — so it lives in Tier 2 as a ratio outlier.
    # Verified against real CY2024 data; see ASSUMPTIONS.md §4.
    addon_min_volume: int = 30            # suppress orphan/ratio on tiny counts

    # --- Tier 1: clinical-time impossibility ------------------------------
    # A flag means billed time-code minutes exceed what even a generous fixed
    # clinical team could log in the year — impossible regardless of how the NPI
    # is staffed. One uniform ceiling, not an individual/org split: staffing is
    # unknowable from public data, and an "individual" NPI can still direct
    # clinical staff (CCM/RPM time codes are clinical-staff time). The defensible
    # move is a single generous bar — a flag then is unarguable.
    fte_minutes_per_year: int = 120_000       # ~2,000 work-hours per FTE
    clinical_staff_ceiling_fte: float = 8.0   # the generous team-size bar
    time_min_units: int = 50                  # suppress on tiny time-code volume

    # --- Tier 1: device-supply / per-beneficiary frequency ----------------
    freq_min_benes: int = 5               # suppress ratios built on noise

    # --- Tier 2: setup / monitoring ratio --------------------------------
    # Demoted from Tier 1 — confounded on public data by CMS <=10-bene row
    # suppression and by billing orgs splitting setup vs. monitoring across NPIs.
    churn_ratio: float = 3.0              # 99453 benes / 99454 benes above this
    churn_min_setups: int = 200
    phantom_setup_ratio: float = 0.02     # ~no setups for a large panel
    phantom_min_panel: int = 200

    # --- Tier 2: cohort outliers ------------------------------------------
    cohort_dimensions: tuple[str, ...] = ("taxonomy",)
    min_cohort_size: int = 8              # below this -> cohort-of-one handling
    tier2_min_volume: int = 50            # small-number suppression
    robust_z_threshold: float = 4.0       # robust z above this = outlier

    # --- Tier 2: trend ----------------------------------------------------
    trend_growth_multiple: float = 3.0    # >=Nx year-over-year
    trend_current_floor: int = 1_000      # ignore growth on small absolute volume
    trend_onset_prior_floor: int = 50     # prior vintage "near zero" below this

    # --- Tier 2: add-on ratio --------------------------------------------
    # 99458/99457 as a cohort-relative robust-z outlier (the demoted inversion).
    addon_ratio_z_threshold: float = 3.0

    # --- Tier 2: 99453 setup rate ----------------------------------------
    # 99453 services per beneficiary. The real CY2024 distribution is a
    # degenerate point-mass at 1.0 (MAD = 0) — robust-z is impossible — so this
    # is an absolute threshold from the empirical tail: p99.5 ~= 3, and a
    # panel-wide average above 3 implies most patients had 3+ devices, which is
    # clinically implausible (re-billed setups). A Tier 2 lead, not Tier 1.
    setup_rate_max: float = 3.0

    # --- Tier 2: specialty plausibility -----------------------------------
    specialty_meaningful_volume: int = 200  # min RPM volume to flag a 0-prior

    # --- Escalation / coherence guard -------------------------------------
    # Coherent = a sane setup/monitoring ratio AND not an add-on-ratio outlier
    # (the latter comes from the Tier 2 'addon_ratio' dimension).
    setup_coherent_range: tuple[float, float] = (0.03, 2.5)  # sane 453/454 band

    # --- Layer 3: reassignment clusters (SPEC §7) ------------------------
    # A cluster = providers reassigning Medicare billing to one Group PAC ID.
    # Two guards, because the worst false positive we can produce is calling a
    # legitimate billing company a fraud network:
    #   Guard B — the spine: escalate only when >= N members carry Tier 1
    #             impossibility flags. Node flags drive escalation, not topology.
    #   Guard A — the MSO guard: a large legitimate billing org accumulates
    #             flagged members at the population base rate, so escalation also
    #             requires a statistical *excess* over that rate (Poisson tail),
    #             plus a known-benign Group PAC ID allowlist. Cluster size is
    #             never itself a flag.
    cluster_min_flagged: int = 3          # Guard B: min Tier 1 members to escalate
    cluster_pvalue_max: float = 0.01      # Guard A: max Poisson upper-tail p
    mso_size_threshold: int = 200         # group at/above this is MSO-scale
    benign_group_pacids: frozenset[str] = frozenset()  # Guard A allowlist
