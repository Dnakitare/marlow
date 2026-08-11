"""The flag — the atomic unit of detection output.

A flag is one finding about one NPI. It always carries a plain-language
`explanation` and an `evidence` mapping of the raw numbers behind it, so any
flag can be reconstructed and defended without re-running the engine.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

FLAG_COLUMNS = [
    "npi",
    "vintage",
    "tier",          # 'tier1' | 'tier2' | 'hard_flag'
    "check",         # check slug, e.g. 'addon_inversion'
    "severity",      # 'impossibility' | 'outlier' | 'hard' | 'prior'
    "score",         # numeric magnitude where meaningful (else NaN)
    "explanation",   # human-readable, dossier-ready
    "evidence",      # dict of the raw numbers behind the flag
]


def make_flag(
    *,
    npi: str,
    vintage: int,
    tier: str,
    check: str,
    severity: str,
    explanation: str,
    evidence: dict[str, Any],
    score: float = float("nan"),
) -> dict[str, Any]:
    """Construct one flag record."""
    return {
        "npi": npi,
        "vintage": vintage,
        "tier": tier,
        "check": check,
        "severity": severity,
        "score": score,
        "explanation": explanation,
        "evidence": evidence,
    }


def flags_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Build a flags DataFrame with the canonical columns, even when empty."""
    if not rows:
        return pd.DataFrame(columns=FLAG_COLUMNS)
    return pd.DataFrame(rows, columns=FLAG_COLUMNS)
