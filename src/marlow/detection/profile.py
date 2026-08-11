"""The per-NPI RPM profile — one tidy row per provider.

Both detection tiers operate on this projection rather than the raw long-format
file, so the billing-rule arithmetic is written once and read clearly.
"""
from __future__ import annotations

import pandas as pd

from marlow import schema

# Canonical column order for the RPM codes.
RPM_ORDER: tuple[str, ...] = ("99453", "99454", "99457", "99458")


def build_code_profile(provider_service: pd.DataFrame,
                       codes: tuple[str, ...]) -> pd.DataFrame:
    """Collapse the Physician & Other Practitioners file to one row per NPI for
    an arbitrary set of HCPCS codes.

    Output columns: `npi`, `provider_type`, `state`, and `srvcs_<code>` /
    `benes_<code>` for each code in `codes` (missing codes filled with 0). Rows
    that split a code by place-of-service are summed first. This is the
    family-agnostic core: `build_rpm_profile` is the RPM call, and the same
    builder serves CCM/PCM (scripts/probe_ccm.py) — the generalization test.
    """
    codes = tuple(codes)
    npi_c = schema.require_column(provider_service, schema.PS_NPI, schema.PS_ALIASES)
    hcpcs_c = schema.require_column(provider_service, schema.PS_HCPCS, schema.PS_ALIASES)
    srvcs_c = schema.require_column(provider_service, schema.PS_TOT_SRVCS, schema.PS_ALIASES)
    benes_c = schema.require_column(provider_service, schema.PS_TOT_BENES, schema.PS_ALIASES)
    ptype_c = schema.find_column(provider_service, schema.PS_PROVIDER_TYPE, schema.PS_ALIASES)
    state_c = schema.find_column(provider_service, schema.PS_STATE, schema.PS_ALIASES)

    df = provider_service.copy()
    df[npi_c] = df[npi_c].astype(str)
    df[hcpcs_c] = df[hcpcs_c].astype(str)

    sub = df[df[hcpcs_c].isin(set(codes))].copy()
    # Real CMS CSVs load as strings and carry blanks (suppressed cells); coerce
    # the count columns to numbers so the aggregation sums rather than concats.
    sub[srvcs_c] = pd.to_numeric(sub[srvcs_c], errors="coerce").fillna(0)
    sub[benes_c] = pd.to_numeric(sub[benes_c], errors="coerce").fillna(0)
    all_npis = df[npi_c].drop_duplicates()

    agg = (
        sub.groupby([npi_c, hcpcs_c], as_index=False)
        .agg(srvcs=(srvcs_c, "sum"), benes=(benes_c, "sum"))
    )
    if agg.empty:
        pivot = pd.DataFrame(index=pd.Index([], name=npi_c))
    else:
        pivot = agg.pivot(index=npi_c, columns=hcpcs_c, values=["srvcs", "benes"])
        pivot.columns = [f"{metric}_{code}" for metric, code in pivot.columns]

    wanted = [f"{m}_{c}" for m in ("srvcs", "benes") for c in codes]
    pivot = pivot.reindex(columns=wanted, fill_value=0)
    # Carry every NPI in the file, even those with no row for these codes.
    pivot = pivot.reindex(all_npis).fillna(0)
    pivot[wanted] = pivot[wanted].astype("int64")

    meta = df.groupby(npi_c).agg(
        provider_type=(ptype_c, "first") if ptype_c else (npi_c, "first"),
        state=(state_c, "first") if state_c else (npi_c, "first"),
    )
    if not ptype_c:
        meta["provider_type"] = "Unknown"
    if not state_c:
        meta["state"] = "Unknown"

    profile = pivot.join(meta)
    profile.index.name = "npi"
    return profile.reset_index()


def build_rpm_profile(provider_service: pd.DataFrame) -> pd.DataFrame:
    """RPM profile — one row per NPI with the four RPM code columns."""
    return build_code_profile(provider_service, RPM_ORDER)


# --------------------------------------------------------------------------
# Vectorised billing-rule arithmetic — one definition, reused by both tiers.
# --------------------------------------------------------------------------

def _safe_ratio(numer: pd.Series, denom: pd.Series) -> pd.Series:
    return numer / denom.clip(lower=1)


def addon_ratio(profile: pd.DataFrame) -> pd.Series:
    """99458 services / 99457 services. Above 1.0 is structurally impossible."""
    return _safe_ratio(profile["srvcs_99458"], profile["srvcs_99457"])


def per_beneficiary_rate(profile: pd.DataFrame, code: str) -> pd.Series:
    """Services per beneficiary for a code — bounded by its billing cadence."""
    return _safe_ratio(profile[f"srvcs_{code}"], profile[f"benes_{code}"])


def implied_minutes_for(profile: pd.DataFrame,
                        code_minutes: dict[str, int]) -> pd.Series:
    """Logged professional minutes implied by a set of time-based codes.

    `code_minutes` maps HCPCS code -> minutes per unit. Family-agnostic: RPM
    passes {99457: 20, 99458: 20}; CCM/PCM pass their own map. This is the
    one piece the clinical-time check needed parameterised to generalise.
    """
    total = pd.Series(0, index=profile.index, dtype="int64")
    for code, minutes in code_minutes.items():
        col = f"srvcs_{code}"
        if col in profile.columns:
            total = total + profile[col] * minutes
    return total


def total_rpm_services(profile: pd.DataFrame) -> pd.Series:
    return sum(profile[f"srvcs_{c}"] for c in RPM_ORDER)


def setup_monitoring_ratio(profile: pd.DataFrame) -> pd.Series:
    """99453 (new-setup) beneficiaries / 99454 (monitored) beneficiaries."""
    return _safe_ratio(profile["benes_99453"], profile["benes_99454"])
