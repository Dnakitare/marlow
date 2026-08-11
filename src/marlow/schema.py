"""Canonical column names, flexible column resolution, and NPI validation.

The synthetic generators emit columns under the names CMS actually uses in its
public files. Real CMS files drift in capitalisation and naming between
vintages, so detection code never hard-codes a raw column name — it resolves
through `find_column`, which tolerates the known aliases.
"""
from __future__ import annotations

import pandas as pd

# --------------------------------------------------------------------------
# Medicare Physician & Other Practitioners — by Provider and Service (dataset #2)
# --------------------------------------------------------------------------
# DME and RPM utilisation lives here: one row per (NPI, HCPCS) per vintage.

PS_NPI = "Rndrng_NPI"
PS_HCPCS = "HCPCS_Cd"
PS_HCPCS_DESC = "HCPCS_Desc"
PS_TOT_BENES = "Tot_Benes"
PS_TOT_SRVCS = "Tot_Srvcs"
PS_PROVIDER_TYPE = "Rndrng_Prvdr_Type"
PS_STATE = "Rndrng_Prvdr_State_Abrvtn"
PS_ALLOWED = "Avg_Mdcr_Alowd_Amt"

# Aliases seen across CMS vintages, keyed by the canonical name above.
PS_ALIASES: dict[str, tuple[str, ...]] = {
    PS_NPI: ("Rndrng_NPI", "rndrng_npi", "NPI", "npi"),
    PS_HCPCS: ("HCPCS_Cd", "hcpcs_cd", "HCPCS_Code", "HCPCS"),
    PS_HCPCS_DESC: ("HCPCS_Desc", "hcpcs_desc", "HCPCS_Description"),
    PS_TOT_BENES: ("Tot_Benes", "tot_benes", "Total_Beneficiaries", "Bene_Cnt"),
    PS_TOT_SRVCS: ("Tot_Srvcs", "tot_srvcs", "Total_Services", "Srvc_Cnt"),
    PS_PROVIDER_TYPE: ("Rndrng_Prvdr_Type", "rndrng_prvdr_type", "Provider_Type"),
    PS_STATE: ("Rndrng_Prvdr_State_Abrvtn", "rndrng_prvdr_state_abrvtn", "State"),
    PS_ALLOWED: ("Avg_Mdcr_Alowd_Amt", "avg_mdcr_alowd_amt", "Average_Medicare_Allowed_Amount"),
}

# --------------------------------------------------------------------------
# DMEPOS — Detailed Data by Referring Provider and HCPCS (dataset #3)
# --------------------------------------------------------------------------
# The referral edge. Whether the published PUF keeps the referrer<->supplier
# pairing is Assumption 1 — `Suplr_NPI` is the column whose presence decides it.

DME_RFR_NPI = "Rfrg_NPI"
DME_SUPLR_NPI = "Suplr_NPI"
DME_HCPCS = "HCPCS_Cd"
DME_TOT_SRVCS = "Tot_Suplr_Srvcs"
DME_ALLOWED = "Avg_Suplr_Mdcr_Alowd_Amt"

DME_ALIASES: dict[str, tuple[str, ...]] = {
    DME_RFR_NPI: ("Rfrg_NPI", "rfrg_npi", "RFR_NPI", "Referring_NPI"),
    DME_SUPLR_NPI: ("Suplr_NPI", "suplr_npi", "SUP_NPI", "Supplier_NPI"),
    DME_HCPCS: ("HCPCS_Cd", "hcpcs_cd", "HCPCS"),
    DME_TOT_SRVCS: ("Tot_Suplr_Srvcs", "tot_suplr_srvcs", "Total_Supplier_Services"),
    DME_ALLOWED: ("Avg_Suplr_Mdcr_Alowd_Amt", "avg_suplr_mdcr_alowd_amt"),
}

# --------------------------------------------------------------------------
# NPPES subset (dataset #4) — simplified internal projection
# --------------------------------------------------------------------------

NPPES_NPI = "NPI"
NPPES_ENTITY_TYPE = "entity_type"        # 1 = individual, 2 = organisation
NPPES_TAXONOMY = "taxonomy"
NPPES_ADDRESS = "practice_address"
NPPES_STATE = "state"

# --------------------------------------------------------------------------
# Order and Referring dataset (dataset #7)
# --------------------------------------------------------------------------

ORD_NPI = "NPI"
ORD_DME_ELIGIBLE = "DME"                 # 'Y' / 'N' eligibility flag

# --------------------------------------------------------------------------
# Revalidation Reassignment List — Part B reassignment (the Layer 3 edge)
# --------------------------------------------------------------------------
# Individual NPI -> the Group PAC ID it reassigns Medicare billing rights to.
# The validated SHARES_GROUP_PACID connective edge (FINDINGS_EDGES.md), replacing
# the unavailable referrer->supplier edge.

REASGN_NPI = "Individual NPI"
REASGN_GROUP_PACID = "Group PAC ID"
REASGN_GROUP_NAME = "Group Legal Business Name"
REASGN_GROUP_SIZE = "Group Reassignments and Physician Assistants"  # total group size
REASGN_RECORD_TYPE = "Record Type"


def find_column(df: pd.DataFrame, canonical: str, aliases: dict[str, tuple[str, ...]]) -> str | None:
    """Resolve a canonical column name to whatever the DataFrame actually uses.

    Returns the matching column name, or None if no alias is present. Detection
    code calls this rather than indexing a hard-coded string, so a vintage that
    renames a column degrades to a clear None instead of a KeyError.
    """
    candidates = aliases.get(canonical, (canonical,))
    lowered = {c.lower(): c for c in df.columns}
    for cand in candidates:
        if cand in df.columns:
            return cand
        if cand.lower() in lowered:
            return lowered[cand.lower()]
    return None


def require_column(df: pd.DataFrame, canonical: str, aliases: dict[str, tuple[str, ...]]) -> str:
    """Like `find_column`, but raise with a useful message if absent."""
    col = find_column(df, canonical, aliases)
    if col is None:
        raise KeyError(
            f"Required column '{canonical}' not found. Tried aliases "
            f"{aliases.get(canonical, (canonical,))}; available columns: {list(df.columns)}"
        )
    return col


# --------------------------------------------------------------------------
# NPI validation
# --------------------------------------------------------------------------
# An NPI is a 10-digit identifier. Validity is the Luhn checksum over the
# string "80840" + NPI (the NPI's ISO issuer prefix). Used both to mint
# realistic synthetic NPIs and to sanity-check NPI columns in real files.

def _luhn_check_digit(payload: str) -> int:
    """Luhn check digit for `payload` (the digits *before* the check digit)."""
    total = 0
    for i, ch in enumerate(reversed(payload)):
        d = int(ch)
        if i % 2 == 0:  # position 2,4,... from the right of the full string -> doubled
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - (total % 10)) % 10


def make_npi(base9: int) -> str:
    """Mint a checksum-valid 10-digit NPI from a 9-digit base integer."""
    if not 0 <= base9 <= 999_999_999:
        raise ValueError(f"base9 must be a 9-digit value, got {base9}")
    base = f"{base9:09d}"
    check = _luhn_check_digit("80840" + base)
    return base + str(check)


def validate_npi(npi: str) -> bool:
    """True if `npi` is a 10-digit string with a valid NPI Luhn checksum."""
    s = str(npi).strip()
    if len(s) != 10 or not s.isdigit():
        return False
    return _luhn_check_digit("80840" + s[:9]) == int(s[9])
