"""Hard flags — near-tautological findings from the cross-reference datasets.

These do not need statistics. The Order-and-Referring dataset lists every NPI
legally eligible to order or refer; an NPI that appears as a DME referrer while
absent from (or ineligible on) that list cannot lawfully have originated the
referral. A free, decisive flag (spec §5 dataset #7, §7).
"""
from __future__ import annotations

import pandas as pd

from marlow import schema
from marlow.detection.flags import flags_frame, make_flag


def check_referral_eligibility(dmepos: pd.DataFrame, order_referring: pd.DataFrame,
                               vintage: int) -> pd.DataFrame:
    """Flag DME referrers absent from / ineligible on the Order-and-Referring list."""
    rfr_c = schema.require_column(dmepos, schema.DME_RFR_NPI, schema.DME_ALIASES)
    srvcs_c = schema.find_column(dmepos, schema.DME_TOT_SRVCS, schema.DME_ALIASES)
    allowed_c = schema.find_column(dmepos, schema.DME_ALLOWED, schema.DME_ALIASES)

    dme = dmepos.copy()
    dme[rfr_c] = dme[rfr_c].astype(str)

    eligibility: dict[str, str] = {
        str(n): str(d).strip().upper()
        for n, d in zip(order_referring[schema.ORD_NPI],
                        order_referring[schema.ORD_DME_ELIGIBLE])
    }

    rows = []
    for npi, edges in dme.groupby(rfr_c):
        status = eligibility.get(npi)
        if status == "Y":
            continue
        reason = ("absent from the Order-and-Referring eligibility list"
                  if status is None
                  else f"listed as DME-ineligible (DME='{status}')")
        n_edges = len(edges)
        srvcs = int(edges[srvcs_c].sum()) if srvcs_c else 0
        exposure = (
            float((edges[srvcs_c] * edges[allowed_c]).sum())
            if srvcs_c and allowed_c else 0.0
        )
        rows.append(make_flag(
            npi=npi, vintage=vintage, tier="hard_flag",
            check="ineligible_referrer", severity="hard", score=exposure,
            explanation=(
                f"NPI {npi} appears as a DME referrer on {n_edges} supplier "
                f"edge(s) ({srvcs:,} services, ~${exposure:,.0f} Medicare "
                f"allowed) but is {reason}. An NPI not eligible to order or "
                f"refer cannot lawfully originate these referrals."
            ),
            evidence={"referral_edges": n_edges, "total_services": srvcs,
                      "estimated_allowed": round(exposure, 2),
                      "eligibility_status": status or "absent"},
        ))
    return flags_frame(rows)
