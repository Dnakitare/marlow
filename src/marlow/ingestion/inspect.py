"""The four data assumptions (spec §8) as empirical inspectors.

These settle, by inspecting real file schemas and samples, the questions that
gate the architecture. A failure on an early assumption changes the design, so
they run before any modelling. Each inspector takes already-loaded DataFrames
so it is testable now against the synthetic harness and later against real CMS
files — the loading (API sample vs. full CSV) is the CLI's job.

Assumptions 1 and 2 are answerable from a few hundred sample rows; 3 and 4 need
full vintages (Data Sources doc §6).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from marlow import schema
from marlow.detection.tier1 import run_tier1
from marlow.detection.config import DetectionConfig
from marlow.detection.profile import build_rpm_profile
from marlow.reference import RPM_CODES


@dataclass
class AssumptionResult:
    """The outcome of one assumption check."""

    number: int
    name: str
    passed: bool | None              # None = could not be determined
    summary: str
    recommendation: str = ""
    details: dict = field(default_factory=dict)

    @property
    def status(self) -> str:
        return {True: "PASS", False: "FAIL", None: "INCONCLUSIVE"}[self.passed]


def read_sample(path: str, *, nrows: int | None = None) -> pd.DataFrame:
    """Load a CSV (local path or URL). Pass `nrows` for cheap header+sample reads."""
    return pd.read_csv(path, nrows=nrows, dtype=str, low_memory=False)


# --------------------------------------------------------------------------
# Assumption 1 — DMEPOS preserves the referrer -> supplier pairing
# --------------------------------------------------------------------------

def inspect_assumption_1(dmepos_detailed: pd.DataFrame,
                         dmepos_supplier: pd.DataFrame | None = None) -> AssumptionResult:
    """Most load-bearing check: can the REFERS_TO edge be observed?

    PASS  — a supplier-NPI column sits in the same rows as the referrer NPI.
    INCONCLUSIVE — no pairing in the detailed file, but a supplier file exists;
                   the edge may be reconstructable across the two.
    FAIL  — no supplier identity at all; Layer 3 must be redesigned around
            SHARES_ADDRESS / SHARES_SPONSOR edges.
    """
    rfr = schema.find_column(dmepos_detailed, schema.DME_RFR_NPI, schema.DME_ALIASES)
    sup = schema.find_column(dmepos_detailed, schema.DME_SUPLR_NPI, schema.DME_ALIASES)
    srvcs = schema.find_column(dmepos_detailed, schema.DME_TOT_SRVCS, schema.DME_ALIASES)
    allowed = schema.find_column(dmepos_detailed, schema.DME_ALLOWED, schema.DME_ALIASES)
    weights_ok = bool(srvcs) and bool(allowed)
    details = {
        "referrer_column": rfr, "supplier_column": sup,
        "service_count_column": srvcs, "allowed_amount_column": allowed,
        "edge_weight_columns_present": weights_ok,
        "columns": list(dmepos_detailed.columns),
    }

    if rfr and sup:
        return AssumptionResult(
            1, "DMEPOS preserves the referrer->supplier pairing", True,
            summary=(f"Detailed file carries both referrer ('{rfr}') and supplier "
                     f"('{sup}') NPI columns in the same rows. The REFERS_TO edge "
                     f"is directly observable; the Layer 3 graph stands as designed."
                     + ("" if weights_ok else
                        " WARNING: service-count and/or allowed-amount columns "
                        "were not found — edge weights need another source.")),
            recommendation="Proceed with Layer 3 as specified.",
            details=details)

    sup_in_companion = (
        dmepos_supplier is not None
        and schema.find_column(dmepos_supplier, schema.DME_SUPLR_NPI, schema.DME_ALIASES)
    )
    if sup_in_companion:
        return AssumptionResult(
            1, "DMEPOS preserves the referrer->supplier pairing", None,
            summary=("The detailed file has no supplier NPI, but a by-Supplier "
                     "companion file is present. The referrer<->supplier edge may "
                     "be reconstructable across the two files — investigate the "
                     "shared join keys (HCPCS, geography, vintage) before "
                     "committing."),
            recommendation=("Analyse cross-file join keys. If the edge cannot be "
                            "reconstructed cleanly, fall back to the FAIL plan."),
            details=details)

    return AssumptionResult(
        1, "DMEPOS preserves the referrer->supplier pairing", False,
        summary=("No supplier-NPI column in the detailed file and no usable "
                 "by-Supplier companion. The observed REFERS_TO edge cannot be "
                 "built from this PUF."),
        recommendation=("Redesign Layer 3 around SHARES_ADDRESS and "
                        "SHARES_SPONSOR connective edges (spec §7). Do not "
                        "over-promise edge fidelity."),
        details=details)


# --------------------------------------------------------------------------
# Assumption 2 — RPM granularity in Physician & Other Practitioners
# --------------------------------------------------------------------------

def inspect_assumption_2(provider_service: pd.DataFrame) -> AssumptionResult:
    """Do the four RPM codes appear as their own per-NPI rows, with a
    beneficiary-count column (Check 4 needs it)?"""
    npi = schema.find_column(provider_service, schema.PS_NPI, schema.PS_ALIASES)
    hcpcs = schema.find_column(provider_service, schema.PS_HCPCS, schema.PS_ALIASES)
    srvcs = schema.find_column(provider_service, schema.PS_TOT_SRVCS, schema.PS_ALIASES)
    benes = schema.find_column(provider_service, schema.PS_TOT_BENES, schema.PS_ALIASES)

    if not (npi and hcpcs):
        return AssumptionResult(
            2, "RPM granularity in Physician & Other Practitioners", False,
            summary=f"Could not locate NPI and/or HCPCS columns. Found: "
                    f"{list(provider_service.columns)}",
            recommendation="Confirm this is the by-Provider-and-Service file.",
            details={"npi_column": npi, "hcpcs_column": hcpcs})

    codes_present = {
        code: int((provider_service[hcpcs].astype(str) == code).sum())
        for code in RPM_CODES
    }
    all_codes = all(n > 0 for n in codes_present.values())
    details = {
        "npi_column": npi, "hcpcs_column": hcpcs,
        "service_count_column": srvcs, "beneficiary_count_column": benes,
        "rpm_code_row_counts": codes_present,
    }

    if all_codes and srvcs and benes:
        return AssumptionResult(
            2, "RPM granularity in Physician & Other Practitioners", True,
            summary=("All four RPM codes (99453/99454/99457/99458) appear as their "
                     "own per-NPI rows, and both service-count and "
                     "beneficiary-count columns are present. Tier 1 checks "
                     "(including the device-supply ceiling) are fully supported."),
            recommendation="Proceed with Layer 2 on this file.",
            details=details)

    missing = [c for c, n in codes_present.items() if n == 0]
    problems = []
    if missing:
        problems.append(f"RPM codes absent as own rows: {missing}")
    if not benes:
        problems.append("no beneficiary-count column (device-supply ceiling check #4 needs it)")
    if not srvcs:
        problems.append("no service-count column")
    return AssumptionResult(
        2, "RPM granularity in Physician & Other Practitioners", False,
        summary="; ".join(problems),
        recommendation=("If RPM codes are bundled into an E&M rollup, the "
                        "per-code Tier 1 checks are not computable from this "
                        "file — re-source or rescope."),
        details=details)


# --------------------------------------------------------------------------
# Assumption 3 — cross-vintage NPI linkage is stable
# --------------------------------------------------------------------------

def inspect_assumption_3(provider_service_v1: pd.DataFrame,
                         provider_service_v2: pd.DataFrame,
                         *, min_persistence: float = 0.85) -> AssumptionResult:
    """Measure NPI persistence and trait consistency across two vintages.

    Not building the linkage — just measuring whether NPI is a stable enough
    key for trustworthy trend deltas (the trend and sudden-subgraph signals
    depend on it).
    """
    npi1 = schema.require_column(provider_service_v1, schema.PS_NPI, schema.PS_ALIASES)
    npi2 = schema.require_column(provider_service_v2, schema.PS_NPI, schema.PS_ALIASES)
    set1 = set(provider_service_v1[npi1].astype(str))
    set2 = set(provider_service_v2[npi2].astype(str))
    overlap = set1 & set2
    persistence = len(overlap) / len(set1) if set1 else 0.0

    # Provider-type consistency on the overlap (Physician & Service carries
    # provider type rather than NPPES taxonomy).
    pt1 = schema.find_column(provider_service_v1, schema.PS_PROVIDER_TYPE, schema.PS_ALIASES)
    pt2 = schema.find_column(provider_service_v2, schema.PS_PROVIDER_TYPE, schema.PS_ALIASES)
    consistency: float | None = None
    if pt1 and pt2 and overlap:
        m1 = provider_service_v1.groupby(npi1)[pt1].first()
        m2 = provider_service_v2.groupby(npi2)[pt2].first()
        common = list(overlap)
        agree = (m1.reindex(common).astype(str) == m2.reindex(common).astype(str))
        consistency = float(agree.mean())

    details = {
        "vintage1_npis": len(set1), "vintage2_npis": len(set2),
        "overlap": len(overlap), "persistence_rate": round(persistence, 4),
        "provider_type_consistency": (round(consistency, 4)
                                      if consistency is not None else None),
    }
    passed = persistence >= min_persistence and (consistency is None or consistency >= 0.95)
    return AssumptionResult(
        3, "Cross-vintage NPI linkage is stable", passed,
        summary=(f"{persistence:.1%} of vintage-1 NPIs persist into vintage 2"
                 + (f"; provider type is consistent on {consistency:.1%} of them."
                    if consistency is not None else ".")),
        recommendation=("NPI is a sound trend key." if passed else
                        "Persistence is low — build a stable internal entity ID "
                        "with cross-vintage entity resolution before trusting "
                        "trend deltas (spec §4, Layer 1)."),
        details=details)


# --------------------------------------------------------------------------
# Assumption 4 — the simplest impossibility check fires cleanly
# --------------------------------------------------------------------------

def inspect_assumption_4(provider_service: pd.DataFrame, vintage: int, *,
                         max_defensible_flags: int = 1_000,
                         config: DetectionConfig | None = None) -> AssumptionResult:
    """Run the Tier 1 impossibility checks across a real vintage and confirm they
    produce a small, defensible flag set — not tens of thousands."""
    config = config or DetectionConfig()
    profile = build_rpm_profile(provider_service)
    flags = run_tier1(provider_service, vintage, config)
    by_check = (flags.groupby("check")["npi"].nunique().sort_index().to_dict()
                if not flags.empty else {})
    total = int(flags["npi"].nunique()) if not flags.empty else 0
    passed = total <= max_defensible_flags
    return AssumptionResult(
        4, "Impossibility checks fire cleanly", passed,
        summary=(f"The Tier 1 checks flagged {total:,} distinct NPIs across the "
                 f"{vintage} vintage ({len(profile):,} NPIs screened). "
                 f"By check: {by_check}."),
        recommendation=("A small, defensible set — the checks are usable as-is."
                        if passed else
                        f"Over {max_defensible_flags:,} flags is a flood — revisit "
                        f"thresholds and aggregation before relying on the checks."),
        details={"flagged_npis": total, "npis_screened": len(profile),
                 "by_check": by_check},
    )
