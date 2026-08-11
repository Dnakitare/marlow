"""Tier 1 — impossibility checks.

Near-tautological arithmetic violations, not statistical suggestions. Each
check fires per-NPI per-vintage and self-explains. These are the crown jewels:
a Tier 1 flag escalates to a case candidate on its own (spec §6).

The three checks, each a genuine clock- or calendar-bounded arithmetic
impossibility:
  1. addon_orphan              — 99458 billed with zero 99457 (add-on, no primary)
  2. clinical_time_impossibility — implied minutes exceed available clinician time
  3. device_supply_ceiling     — 99454/99457 billed more times/beneficiary than
                                 the 30-day / monthly calendar allows

The 99453 setup-rate check and the setup/monitoring-ratio check were demoted to
Tier 2 — neither is a pure arithmetic impossibility on real public data (the
former has a degenerate distribution; the latter is confounded by CMS's
<=10-beneficiary row suppression and by billing orgs splitting setup vs.
monitoring across NPIs). See tier2.py and ASSUMPTIONS.md §4.
"""
from __future__ import annotations

import pandas as pd

from marlow.detection import profile as prof
from marlow.detection.config import DetectionConfig
from marlow.detection.flags import flags_frame, make_flag
from marlow.reference import RPM_CODES, RPM_TIME_MINUTES

# Codes with a genuine calendar-based per-beneficiary annual ceiling: 99454
# (once per 30 days) and 99457 (once per calendar month) -> ~13 max/year. These
# are real arithmetic impossibilities. 99458 is unbounded per month; 99453 has
# no calendar ceiling (once per device) and was demoted to a Tier 2 lead — see
# tier2.setup_rate_outliers and ASSUMPTIONS.md §4.
_FREQUENCY_CEILINGS = {
    code: rc.max_per_bene_year
    for code, rc in RPM_CODES.items()
    if rc.max_per_bene_year is not None
}


# --------------------------------------------------------------------------
# Check 1 — add-on orphan
# --------------------------------------------------------------------------
# 99458 billed with zero 99457 is the one genuine impossibility in this family:
# an add-on with no primary. The strict inversion (99458 > 99457) is NOT
# impossible — 99458 is billable in unlimited increments per patient-month — and
# is handled as a Tier 2 cohort-relative ratio outlier instead (see
# tier2.addon_ratio_outliers; ASSUMPTIONS.md §4). On public CMS aggregates this
# check fires on nothing — claims editing already prevents orphans — but it is
# kept, correct, for other data sources and future vintages.

def check_addon_orphan(profile: pd.DataFrame, vintage: int,
                       config: DetectionConfig) -> list[dict]:
    s457, s458 = profile["srvcs_99457"], profile["srvcs_99458"]
    mask = (s457 == 0) & (s458 >= config.addon_min_volume)
    out = []
    for _, r in profile[mask].iterrows():
        c458 = int(r["srvcs_99458"])
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier1",
            check="addon_orphan", severity="impossibility", score=float(c458),
            explanation=(
                f"Billed {c458:,} units of 99458 (RPM add-on) with zero units of "
                f"99457 (the required primary code). 99458 is an add-on that "
                f"cannot be billed without a same-month 99457 — a 99458 with no "
                f"99457 at all is structurally impossible."
            ),
            evidence={"srvcs_99457": 0, "srvcs_99458": c458},
        ))
    return out


# --------------------------------------------------------------------------
# Check 2 — clinical-time impossibility (family-agnostic)
# --------------------------------------------------------------------------
# "Billed human-minutes exceed the time any realistically-staffed clinical team
# could physically have logged." A pure sum of (units x minutes-per-unit)
# against ONE generous fixed ceiling — `clinical_staff_ceiling_fte` FTEs. There
# is no individual/org split: staffing is unknowable from public data, and an
# "individual" NPI can still direct clinical staff (CCM/RPM time codes are
# clinical-staff time). A single generous bar makes every flag unarguable —
# "exceeds even an 8-FTE team." Parameterising the code->minutes map is the
# whole generalisation: RPM and CCM share this body (FINDINGS_CCM.md).

def check_time_impossibility(profile: pd.DataFrame, code_minutes: dict[str, int],
                             vintage: int, config: DetectionConfig, *,
                             family: str,
                             check_name: str = "clinical_time_impossibility",
                             ) -> list[dict]:
    minutes = prof.implied_minutes_for(profile, code_minutes)
    units = pd.Series(0, index=profile.index, dtype="int64")
    for code in code_minutes:
        col = f"srvcs_{code}"
        if col in profile.columns:
            units = units + profile[col]
    code_list = ", ".join(sorted(code_minutes))
    ceiling = config.clinical_staff_ceiling_fte * config.fte_minutes_per_year
    out = []
    for idx, r in profile.iterrows():
        total_units = int(units.loc[idx])
        if total_units < config.time_min_units:
            continue
        implied = int(minutes.loc[idx])
        if implied <= ceiling:
            continue
        over = implied / ceiling
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier1", check=check_name,
            severity="impossibility", score=over,
            explanation=(
                f"{family} time-based codes ({code_list}) imply {implied:,} "
                f"minutes ({implied / 60:,.0f} hours) of logged professional "
                f"time. That exceeds what {config.clinical_staff_ceiling_fte:g} "
                f"full-time clinical staff could log in a year "
                f"({ceiling:,.0f} minutes) by {over:.1f}x — impossible regardless "
                f"of how this NPI is staffed."
            ),
            evidence={"family": family, "time_codes": code_list,
                      "total_time_units": total_units, "implied_minutes": implied,
                      "ceiling_minutes": int(ceiling),
                      "ceiling_fte": config.clinical_staff_ceiling_fte},
        ))
    return out


def check_clinical_time_impossibility(profile: pd.DataFrame, vintage: int,
                                      config: DetectionConfig) -> list[dict]:
    """RPM clinical-time impossibility — the RPM call into the generic check."""
    return check_time_impossibility(profile, RPM_TIME_MINUTES, vintage, config,
                                    family="RPM")


# --------------------------------------------------------------------------
# Check 3 — device-supply / per-beneficiary frequency ceiling
# --------------------------------------------------------------------------

def check_device_supply_ceiling(profile: pd.DataFrame, vintage: int,
                                config: DetectionConfig) -> list[dict]:
    out = []
    for code, ceiling in _FREQUENCY_CEILINGS.items():
        rate = prof.per_beneficiary_rate(profile, code)
        benes = profile[f"benes_{code}"]
        mask = (benes >= config.freq_min_benes) & (rate > ceiling)
        for idx, r in profile[mask].iterrows():
            srvcs, b = int(r[f"srvcs_{code}"]), int(r[f"benes_{code}"])
            obs = rate.loc[idx]
            rc = RPM_CODES[code]
            out.append(make_flag(
                npi=str(r["npi"]), vintage=vintage, tier="tier1",
                check="device_supply_ceiling", severity="impossibility",
                score=obs / ceiling,
                explanation=(
                    f"Code {code} ({rc.name}) billed {srvcs:,} services across "
                    f"{b:,} beneficiaries = {obs:.1f} services per beneficiary. "
                    f"Its billing rule ({rc.frequency}) caps this at ~{ceiling} "
                    f"per beneficiary per year; the observed rate is "
                    f"arithmetically impossible."
                ),
                evidence={"code": code, "srvcs": srvcs, "benes": b,
                          "per_bene_rate": round(float(obs), 2),
                          "ceiling": ceiling},
            ))
    return out


# --------------------------------------------------------------------------
# Orchestrator
# --------------------------------------------------------------------------

def run_tier1(provider_service: pd.DataFrame, vintage: int,
              config: DetectionConfig | None = None) -> pd.DataFrame:
    """Run the three Tier 1 impossibility checks; return a flags DataFrame."""
    config = config or DetectionConfig()
    profile = prof.build_rpm_profile(provider_service)
    rows: list[dict] = []
    rows += check_addon_orphan(profile, vintage, config)
    rows += check_clinical_time_impossibility(profile, vintage, config)
    rows += check_device_supply_ceiling(profile, vintage, config)
    return flags_frame(rows)
