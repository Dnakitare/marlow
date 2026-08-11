"""Tier 2 — cohort-relative statistical outliers.

Where Tier 1 finds arithmetic violations, Tier 2 finds providers whose data
does not look like their peers'. Six independent dimensions:

  * volume               — robust outlier within a specialty cohort
  * trend_onset / _growth — year-over-year change within an NPI
  * specialty_implausible — RPM billed by a taxonomy with no monitoring rationale
  * addon_ratio          — 99458/99457 far above the cohort (the demoted
                           inversion check — not impossible, just anomalous)
  * setup_rate           — 99453 setups per beneficiary above a plausible device
                           count (the demoted device-supply check)
  * setup_monitoring_ratio — 99453-setup vs 99454-monitoring imbalance (the
                           demoted setup/monitoring check — confounded on public
                           data by row suppression and cross-NPI billing)

A single Tier 2 dimension is a *lead*, not a case (spec §6). Escalation lives
in `pipeline.py`. The headline metric throughout is 99457 — first-20-minute
monitoring volume, the cleanest single measure of RPM activity.

Robust statistics (median / MAD), never mean / SD: fraud fattens the tail and
poisons the mean, which would let fraudsters raise the very bar meant to catch
them.
"""
from __future__ import annotations

import pandas as pd

from marlow import schema
from marlow.detection import profile as prof
from marlow.detection.config import DetectionConfig
from marlow.detection.flags import flags_frame, make_flag
from marlow.reference import specialty_plausibility

# The metric scored for volume and trend.
_METRIC = "srvcs_99457"


def robust_zscore(series: pd.Series) -> pd.Series:
    """Robust z-equivalent: (value - median) / (1.4826 * MAD).

    Returns all-zero when the cohort has no dispersion (MAD == 0).
    """
    s = series.astype(float)
    med = s.median()
    mad = (s - med).abs().median()
    scale = 1.4826 * mad
    if scale == 0 or pd.isna(scale):
        return pd.Series(0.0, index=series.index)
    return (s - med) / scale


def attach_cohort(profile: pd.DataFrame, nppes: pd.DataFrame,
                  config: DetectionConfig) -> pd.DataFrame:
    """Add `taxonomy` and `cohort` columns to a profile."""
    tax = (
        nppes[[schema.NPPES_NPI, schema.NPPES_TAXONOMY]]
        .rename(columns={schema.NPPES_NPI: "npi", schema.NPPES_TAXONOMY: "taxonomy"})
    )
    tax["npi"] = tax["npi"].astype(str)
    out = profile.merge(tax, on="npi", how="left")
    out["taxonomy"] = out["taxonomy"].fillna("unknown")

    parts = []
    for dim in config.cohort_dimensions:
        if dim in ("taxonomy", "state"):
            parts.append(out[dim].astype(str))
        else:
            raise NotImplementedError(
                f"cohort dimension '{dim}' not supported in this slice "
                f"(taxonomy, state). Size-band cohorts are a production extension."
            )
    out["cohort"] = parts[0] if len(parts) == 1 else parts[0].str.cat(parts[1:], sep="|")
    return out


# --------------------------------------------------------------------------
# Dimension: volume
# --------------------------------------------------------------------------

def cohort_volume_outliers(profile_cohort: pd.DataFrame, vintage: int,
                           config: DetectionConfig) -> list[dict]:
    out = []
    for cohort, grp in profile_cohort.groupby("cohort"):
        if len(grp) < config.min_cohort_size:
            continue  # cohort-of-one: no peers — defer to the specialty prior
        z = robust_zscore(grp[_METRIC])
        median = grp[_METRIC].median()
        for idx, r in grp.iterrows():
            vol, zz = int(r[_METRIC]), float(z.loc[idx])
            if vol < config.tier2_min_volume or zz <= config.robust_z_threshold:
                continue
            out.append(make_flag(
                npi=str(r["npi"]), vintage=vintage, tier="tier2",
                check="volume", severity="outlier", score=zz,
                explanation=(
                    f"99457 monitoring volume of {vol:,} services places this NPI "
                    f"at robust z = {zz:.1f} within its '{cohort}' peer cohort "
                    f"(n={len(grp)}, median {median:,.0f}). Volume alone is a "
                    f"lead, not a case — escalation requires either an "
                    f"impossibility or convergence with another signal."
                ),
                evidence={"metric": _METRIC, "value": vol, "robust_z": round(zz, 2),
                          "cohort": cohort, "cohort_size": len(grp),
                          "cohort_median": float(median)},
            ))
    return out


# --------------------------------------------------------------------------
# Dimension: specialty plausibility
# --------------------------------------------------------------------------

def specialty_implausibility(profile_cohort: pd.DataFrame, vintage: int,
                             config: DetectionConfig) -> list[dict]:
    total = prof.total_rpm_services(profile_cohort)
    out = []
    for idx, r in profile_cohort.iterrows():
        taxonomy = str(r["taxonomy"])
        if specialty_plausibility(taxonomy) > 0.0:
            continue
        vol = int(total.loc[idx])
        if vol < config.specialty_meaningful_volume:
            continue
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier2",
            check="specialty_implausible", severity="prior", score=vol,
            explanation=(
                f"Taxonomy '{taxonomy}' has no recognised physiologic-monitoring "
                f"rationale (RPM plausibility prior = 0.0) yet billed {vol:,} RPM "
                f"services. RPM legitimately concentrates in cardiology, "
                f"endocrinology, primary care, internal medicine and nephrology."
            ),
            evidence={"taxonomy": taxonomy, "total_rpm_services": vol,
                      "plausibility_prior": 0.0},
        ))
    return out


# --------------------------------------------------------------------------
# Dimension: add-on ratio
# --------------------------------------------------------------------------
# The demoted inversion check. 99458/99457 is not bounded by arithmetic — 99458
# is billable in unlimited increments per patient-month — but a provider whose
# ratio sits far above its cohort is billing implausibly time-intensive
# monitoring across the whole panel. A statistical lead, not an impossibility.

def addon_ratio_outliers(profile_cohort: pd.DataFrame, vintage: int,
                         config: DetectionConfig) -> list[dict]:
    out = []
    for cohort, grp in profile_cohort.groupby("cohort"):
        # Only providers with real 99457 volume. A zero-99457 row is an orphan —
        # the Tier 1 addon_orphan check's job, and the ratio is undefined there.
        eligible = grp[grp["srvcs_99457"] >= config.addon_min_volume]
        if len(eligible) < config.min_cohort_size:
            continue
        ratio = prof.addon_ratio(eligible)
        z = robust_zscore(ratio)
        median = float(ratio.median())
        for idx, r in eligible.iterrows():
            rr, zz = float(ratio.loc[idx]), float(z.loc[idx])
            if zz <= config.addon_ratio_z_threshold or rr <= 1.0:
                continue
            out.append(make_flag(
                npi=str(r["npi"]), vintage=vintage, tier="tier2",
                check="addon_ratio", severity="outlier", score=zz,
                explanation=(
                    f"Billed {int(r['srvcs_99458']):,} units of 99458 against "
                    f"{int(r['srvcs_99457']):,} of 99457 — an add-on ratio of "
                    f"{rr:.2f}, robust z = {zz:.1f} within its '{cohort}' cohort "
                    f"(median {median:.2f}). 99458 is unlimited per "
                    f"patient-month, so this is not an impossibility — but a "
                    f"ratio this far above peers means implausibly "
                    f"time-intensive monitoring billed across the panel."
                ),
                evidence={"srvcs_99457": int(r["srvcs_99457"]),
                          "srvcs_99458": int(r["srvcs_99458"]),
                          "addon_ratio": round(rr, 2), "robust_z": round(zz, 2),
                          "cohort": cohort, "cohort_median_ratio": round(median, 2)},
            ))
    return out


# --------------------------------------------------------------------------
# Dimension: 99453 setup rate
# --------------------------------------------------------------------------
# Demoted from a Tier 1 ceiling. 99453 is once-per-device, not once-per-
# calendar-period, so a high setups-per-beneficiary rate is implausible
# (re-billed setups / churn) but not arithmetically impossible. The real
# CY2024 distribution is a point-mass at 1.0 (MAD = 0), so robust-z cannot
# apply — this uses an absolute threshold from the empirical tail.

def setup_rate_outliers(profile_cohort: pd.DataFrame, vintage: int,
                        config: DetectionConfig) -> list[dict]:
    rate = prof.per_beneficiary_rate(profile_cohort, "99453")
    benes = profile_cohort["benes_99453"]
    mask = (benes >= config.freq_min_benes) & (rate > config.setup_rate_max)
    out = []
    for idx, r in profile_cohort[mask].iterrows():
        srvcs, b = int(r["srvcs_99453"]), int(r["benes_99453"])
        rr = float(rate.loc[idx])
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier2",
            check="setup_rate", severity="outlier", score=rr,
            explanation=(
                f"Billed {srvcs:,} units of 99453 (RPM device setup) across "
                f"{b:,} beneficiaries — {rr:.1f} setups per beneficiary. 99453 "
                f"is once per device per patient; a panel-wide average above "
                f"{config.setup_rate_max:g} implies most patients had 3+ "
                f"devices, which is clinically implausible. Not an arithmetic "
                f"impossibility (device count is unbounded) — a Tier 2 lead "
                f"pointing at re-billed setups."
            ),
            evidence={"code": "99453", "srvcs": srvcs, "benes": b,
                      "setups_per_bene": round(rr, 2),
                      "threshold": config.setup_rate_max},
        ))
    return out


# --------------------------------------------------------------------------
# Dimension: setup / monitoring ratio
# --------------------------------------------------------------------------
# Demoted from Tier 1. The 99453-setup vs 99454-monitoring beneficiary ratio is
# a real signal but not an arithmetic impossibility on public data: CMS
# suppresses <=10-beneficiary rows (so "0 setups" can mean "<=10"), and billing
# organisations routinely split setup and monitoring billing across different
# NPIs. A Tier 2 lead — corroborates, never spines a case.

def setup_monitoring_outliers(profile_cohort: pd.DataFrame, vintage: int,
                              config: DetectionConfig) -> list[dict]:
    ratio = prof.setup_monitoring_ratio(profile_cohort)
    b453, b454 = profile_cohort["benes_99453"], profile_cohort["benes_99454"]
    out = []

    churn = (ratio > config.churn_ratio) & (b453 >= config.churn_min_setups)
    for idx, r in profile_cohort[churn].iterrows():
        n453, n454 = int(r["benes_99453"]), int(r["benes_99454"])
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier2",
            check="setup_monitoring_ratio", severity="outlier",
            score=float(ratio.loc[idx]),
            explanation=(
                f"{n453:,} new-patient 99453 setups against only {n454:,} "
                f"beneficiaries with ongoing 99454 device supply (ratio "
                f"{ratio.loc[idx]:.1f}) — one-time setups far outnumbering "
                f"retained monitoring, the churn-billing pattern. A lead: "
                f"monitoring may be billed under another NPI in the same org."
            ),
            evidence={"benes_99453": n453, "benes_99454": n454,
                      "setup_monitoring_ratio": round(float(ratio.loc[idx]), 2),
                      "direction": "churn"},
        ))

    phantom = (b454 >= config.phantom_min_panel) & (ratio < config.phantom_setup_ratio)
    for idx, r in profile_cohort[phantom].iterrows():
        n453, n454 = int(r["benes_99453"]), int(r["benes_99454"])
        out.append(make_flag(
            npi=str(r["npi"]), vintage=vintage, tier="tier2",
            check="setup_monitoring_ratio", severity="outlier",
            score=float(ratio.loc[idx]),
            explanation=(
                f"{n454:,} beneficiaries billed ongoing 99454 monitoring against "
                f"only {n453:,} billing a 99453 setup in this vintage — "
                f"suggestive of phantom patients. A lead, not proof: CMS "
                f"suppresses <=10-beneficiary rows (so {n453} may understate "
                f"setups) and setups may be billed under another NPI in the "
                f"same billing organisation."
            ),
            evidence={"benes_99453": n453, "benes_99454": n454,
                      "setup_monitoring_ratio": round(float(ratio.loc[idx]), 4),
                      "direction": "phantom"},
        ))
    return out


# --------------------------------------------------------------------------
# Dimension: trend
# --------------------------------------------------------------------------

def trend_flags(profile_current: pd.DataFrame, profile_prior: pd.DataFrame,
                vintage: int, config: DetectionConfig) -> list[dict]:
    cur = profile_current[["npi", _METRIC]].rename(columns={_METRIC: "current"})
    pri = profile_prior[["npi", _METRIC]].rename(columns={_METRIC: "prior"})
    merged = cur.merge(pri, on="npi", how="inner")
    out = []
    for _, r in merged.iterrows():
        current, prior = int(r["current"]), int(r["prior"])
        if current < config.trend_current_floor:
            continue
        if prior < config.trend_onset_prior_floor:
            out.append(make_flag(
                npi=str(r["npi"]), vintage=vintage, tier="tier2",
                check="trend_onset", severity="outlier",
                score=current / max(prior, 1),
                explanation=(
                    f"99457 monitoring volume rose from {prior:,} (vintage "
                    f"{vintage - 1}) to {current:,} (vintage {vintage}) — a "
                    f"near-zero baseline switching on to a full-scale program. "
                    f"Legitimate RPM accretes gradually; a sudden onset at scale "
                    f"is the fingerprint of a stood-up operation."
                ),
                evidence={"metric": _METRIC, "prior": prior, "current": current},
            ))
            continue
        mult = current / prior
        if mult >= config.trend_growth_multiple:
            out.append(make_flag(
                npi=str(r["npi"]), vintage=vintage, tier="tier2",
                check="trend_growth", severity="outlier", score=mult,
                explanation=(
                    f"99457 monitoring volume rose {mult:.1f}x year-over-year, "
                    f"from {prior:,} (vintage {vintage - 1}) to {current:,} "
                    f"(vintage {vintage})."
                ),
                evidence={"metric": _METRIC, "prior": prior, "current": current,
                          "growth_multiple": round(mult, 2)},
            ))
    return out


# --------------------------------------------------------------------------
# Orchestrator
# --------------------------------------------------------------------------

def run_tier2(provider_service: pd.DataFrame, nppes: pd.DataFrame, vintage: int,
              config: DetectionConfig | None = None,
              prior_provider_service: pd.DataFrame | None = None) -> pd.DataFrame:
    """Run all Tier 2 dimensions; return a flags DataFrame.

    `prior_provider_service` enables the trend dimension; without it, trend is
    skipped (and the dossier should say so).
    """
    config = config or DetectionConfig()
    profile = prof.build_rpm_profile(provider_service)
    profile = attach_cohort(profile, nppes, config)

    rows: list[dict] = []
    rows += cohort_volume_outliers(profile, vintage, config)
    rows += specialty_implausibility(profile, vintage, config)
    rows += addon_ratio_outliers(profile, vintage, config)
    rows += setup_rate_outliers(profile, vintage, config)
    rows += setup_monitoring_outliers(profile, vintage, config)
    if prior_provider_service is not None:
        prior_profile = prof.build_rpm_profile(prior_provider_service)
        rows += trend_flags(profile, prior_profile, vintage, config)
    return flags_frame(rows)
