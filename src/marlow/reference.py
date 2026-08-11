"""Reference data: RPM CPT codes, billing rules, vintage-pinned policy, and the
specialty-plausibility prior.

Everything a detection check depends on for its *definition* of "impossible" or
"implausible" lives here, so the rules are auditable in one place and a dossier
can cite them. Per the spec (§6), checks are only valid if the billing rules
they encode hold — so they are stated explicitly rather than buried in code.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# --------------------------------------------------------------------------
# RPM CPT codes
# --------------------------------------------------------------------------
# Allowed amounts are approximate national Medicare 2023 figures, used only for
# dollar-exposure estimates and synthetic generation — never for adjudication.

@dataclass(frozen=True)
class RPMCode:
    code: str
    name: str
    kind: str              # 'setup' | 'device' | 'time' | 'time_addon'
    frequency: str         # human-readable billing-frequency rule
    # Maximum times this code can be billed for a single beneficiary in one
    # calendar year. None where the code is genuinely unbounded (99458).
    max_per_bene_year: int | None
    minutes: int | None    # logged professional minutes each unit represents
    addon_of: str | None   # parent code, if this is an add-on
    allowed_amount: float  # approx national Medicare allowed amount (USD)


RPM_CODES: dict[str, RPMCode] = {
    "99453": RPMCode(
        code="99453",
        name="RPM initial setup & patient education",
        kind="setup",
        frequency="once per device per patient (one-time, not recurring)",
        # No calendar-based annual ceiling: 99453 is once *per device*, and a
        # patient's device count is not bounded by the calendar. Real CY2024
        # data is a degenerate point-mass at exactly 1.0 (MAD = 0). A high
        # per-beneficiary rate is re-billed setups (churn) — a Tier 2 lead, not
        # a Tier 1 impossibility (see ASSUMPTIONS.md §4, device-supply re-tune).
        max_per_bene_year=None,
        minutes=None,
        addon_of=None,
        allowed_amount=19.32,
    ),
    "99454": RPMCode(
        code="99454",
        name="RPM device supply with daily recordings",
        kind="device",
        frequency="once per patient per 30 days",
        # 30-day cadence -> at most ~12-13 billings per beneficiary per year.
        max_per_bene_year=13,
        minutes=None,
        addon_of=None,
        allowed_amount=46.83,
    ),
    "99457": RPMCode(
        code="99457",
        name="RPM treatment management, first 20 minutes",
        kind="time",
        frequency="once per patient per calendar month (>=20 min + interactive contact)",
        max_per_bene_year=13,
        minutes=20,
        addon_of=None,
        allowed_amount=47.87,
    ),
    "99458": RPMCode(
        code="99458",
        name="RPM treatment management, each additional 20 minutes",
        kind="time_addon",
        frequency="add-on to 99457; unlimited increments per month",
        max_per_bene_year=None,  # genuinely unbounded per beneficiary
        minutes=20,
        addon_of="99457",
        allowed_amount=38.49,
    ),
}

# Convenience groupings used across the detection layer.
RPM_CODE_SET: frozenset[str] = frozenset(RPM_CODES)
RPM_TIME_CODES: tuple[str, ...] = ("99457", "99458")
RPM_SETUP_CODE = "99453"
RPM_DEVICE_CODE = "99454"
RPM_TIME_PRIMARY = "99457"
RPM_TIME_ADDON = "99458"

# code -> logged minutes per unit, for the clinical-time impossibility check.
RPM_TIME_MINUTES: dict[str, int] = {
    c: rc.minutes for c, rc in RPM_CODES.items() if rc.minutes
}


# --------------------------------------------------------------------------
# Care-management codes — CCM and PCM (the generalization target)
# --------------------------------------------------------------------------
# Calendar-month, time-based codes, like RPM 99457/99458. The clinical-time
# impossibility check is family-agnostic: it sums billed human-minutes and
# compares to available clinician time. These definitions were confirmed
# against CMS MLN909188 (Chronic Care Management Services) and the CMS PFS —
# NOT ported from the RPM rules; CCM has its own thresholds and add-on
# structure (e.g. 99439 is capped at 2 units/month; RPM 99458 is unbounded).

@dataclass(frozen=True)
class CareMgmtCode:
    code: str
    name: str
    minutes: int            # logged minutes one unit represents
    time_pool: str          # 'clinical_staff' | 'physician' — who logs the time
    addon_of: str | None    # parent base code, if this is an add-on
    max_per_month: int | None  # per-patient monthly billing cap, if any


CCM_CODES: dict[str, CareMgmtCode] = {
    # Non-complex CCM — clinical staff time.
    "99490": CareMgmtCode("99490", "CCM, first 20 min clinical staff",
                          20, "clinical_staff", None, 1),
    "99439": CareMgmtCode("99439", "CCM, each additional 20 min clinical staff",
                          20, "clinical_staff", "99490", 2),
    # Non-complex CCM — physician/QHP personal time.
    "99491": CareMgmtCode("99491", "CCM, first 30 min physician/QHP",
                          30, "physician", None, 1),
    "99437": CareMgmtCode("99437", "CCM, each additional 30 min physician/QHP",
                          30, "physician", "99491", None),
    # Complex CCM — clinical staff time.
    "99487": CareMgmtCode("99487", "Complex CCM, first 60 min clinical staff",
                          60, "clinical_staff", None, 1),
    "99489": CareMgmtCode("99489", "Complex CCM, each additional 30 min clinical staff",
                          30, "clinical_staff", "99487", None),
    # Principal Care Management — physician/QHP personal time.
    "99424": CareMgmtCode("99424", "PCM, first 30 min physician/QHP",
                          30, "physician", None, 1),
    "99425": CareMgmtCode("99425", "PCM, each additional 30 min physician/QHP",
                          30, "physician", "99424", None),
    # Principal Care Management — clinical staff time.
    "99426": CareMgmtCode("99426", "PCM, first 30 min clinical staff",
                          30, "clinical_staff", None, 1),
    "99427": CareMgmtCode("99427", "PCM, each additional 30 min clinical staff",
                          30, "clinical_staff", "99426", None),
}

CCM_CODE_SET: frozenset[str] = frozenset(CCM_CODES)
CCM_ORDER: tuple[str, ...] = tuple(CCM_CODES)
CCM_TIME_MINUTES: dict[str, int] = {c: rc.minutes for c, rc in CCM_CODES.items()}


# --------------------------------------------------------------------------
# Vintage-pinned policy
# --------------------------------------------------------------------------
# Billing rules change by year, so every check is scored against the rules of
# the vintage that produced the data (spec §6, "2026 rule change"). We hold
# CY2023 data now -> checks run on the pre-2026 model. The 2026 rule is encoded
# so it applies automatically once 2026+ vintages land.

@dataclass(frozen=True)
class VintageRules:
    vintage: int
    rpm_device_min_days: int      # min transmitted days required for 99454
    has_99445: bool               # the 2-15 day code introduced Jan 2026
    notes: str


def rules_for(vintage: int) -> VintageRules:
    """Return the billing rules in force for a data vintage."""
    if vintage >= 2026:
        return VintageRules(
            vintage=vintage,
            rpm_device_min_days=16,  # CMS coverage policy still cites 16 in early 2026
            has_99445=True,
            notes=(
                "AMA removed the 16-day requirement from the 99454 descriptor and "
                "added 99445 (2-15 days); 99445 and 99454 are mutually exclusive in "
                "a period. CMS coverage policy still references 16 days as of early "
                "2026 — treat with care."
            ),
        )
    return VintageRules(
        vintage=vintage,
        rpm_device_min_days=16,
        has_99445=False,
        notes="Pre-2026 model: 99454 requires >=16 days of transmitted readings.",
    )


# --------------------------------------------------------------------------
# Specialty-plausibility prior
# --------------------------------------------------------------------------
# RPM legitimately concentrates in specialties that manage chronic physiologic
# conditions. A taxonomy with *no* physiologic-monitoring rationale billing
# meaningful RPM is a flag on its own (spec §6, "Tier-1.5"). Scores are coarse
# on purpose: 1.0 core, 0.5 plausible, 0.0 no legitimate rationale.

SPECIALTY_RPM_PLAUSIBILITY: dict[str, float] = {
    # Core RPM specialties — chronic physiologic monitoring is standard of care.
    "cardiology": 1.0,
    "endocrinology": 1.0,
    "primary care": 1.0,
    "internal medicine": 1.0,
    "family medicine": 1.0,
    "nephrology": 1.0,
    # Plausible — RPM appears but is not central.
    "pulmonology": 0.5,
    "geriatrics": 0.5,
    "nurse practitioner": 0.5,
    "physician assistant": 0.5,
    # No legitimate physiologic-monitoring rationale.
    "chiropractor": 0.0,
    "podiatry": 0.0,
    "physical therapy": 0.0,
    "optometry": 0.0,
    "dermatology": 0.0,
}

# Used when a taxonomy is absent from the table above: unknown, not implausible.
DEFAULT_PLAUSIBILITY = 0.5


def specialty_plausibility(taxonomy: str | None) -> float:
    """Plausibility score in [0, 1] for a taxonomy billing RPM.

    Lookup is case-insensitive and substring-tolerant so it survives the messy
    free-text taxonomy descriptions in real NPPES data.
    """
    if not taxonomy:
        return DEFAULT_PLAUSIBILITY
    key = taxonomy.strip().lower()
    if key in SPECIALTY_RPM_PLAUSIBILITY:
        return SPECIALTY_RPM_PLAUSIBILITY[key]
    for known, score in SPECIALTY_RPM_PLAUSIBILITY.items():
        if known in key or key in known:
            return score
    return DEFAULT_PLAUSIBILITY
