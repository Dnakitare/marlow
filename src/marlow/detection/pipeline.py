"""The Layer 2 pipeline — run every check and resolve a per-NPI verdict.

Convergence is the whole discipline (spec §6, §12):

  * a Tier 1 impossibility       -> case candidate on its own
  * a hard flag                  -> case candidate on its own
  * an implausible specialty     -> case candidate (Tier-1.5)
  * a trend onset from near-zero -> case candidate (Tier-1.5)
  * >=2 ordinary Tier 2 dimensions converging -> case candidate
  * one ordinary Tier 2 dimension -> a lead, not a case

The legit-high-utilizer guard: a volume outlier whose internal ratios are
coherent does NOT count toward convergence. Volume alone is never the flag —
incoherence is.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from marlow.detection.config import DetectionConfig
from marlow.detection.flags import FLAG_COLUMNS
from marlow.detection.hard_flags import check_referral_eligibility
from marlow.detection.profile import build_rpm_profile, setup_monitoring_ratio
from marlow.detection.tier1 import run_tier1
from marlow.detection.tier2 import run_tier2
from marlow.reference import RPM_CODES

VERDICT_COLUMNS = [
    "npi", "status", "basis", "tier1_checks", "tier2_dimensions",
    "hard_flag", "n_flags", "estimated_rpm_allowed",
]

# Tier 2 dimensions that escalate a case on their own (Tier-1.5 class).
_STANDALONE_DIMS = {"specialty_implausible", "trend_onset"}
# Ordinary Tier 2 dimensions — escalate only by converging in pairs.
_ORDINARY_DIMS = {"volume", "trend_growth", "addon_ratio", "setup_rate",
                  "setup_monitoring_ratio"}


@dataclass
class DetectionResult:
    """Everything Layer 2 produced for one vintage."""

    vintage: int
    profile: pd.DataFrame
    tier1: pd.DataFrame
    tier2: pd.DataFrame
    hard: pd.DataFrame
    verdicts: pd.DataFrame

    def all_flags(self) -> pd.DataFrame:
        return pd.concat([self.tier1, self.tier2, self.hard], ignore_index=True)

    def case_candidates(self) -> pd.DataFrame:
        return self.verdicts[self.verdicts["status"] == "case_candidate"]


def _setup_coherence_map(profile: pd.DataFrame, config: DetectionConfig) -> dict[str, bool]:
    """Per-NPI: is the setup/monitoring ratio in a sane band? One half of the
    coherence guard — the other half ('not an add-on-ratio outlier') is a Tier 2
    result, combined in `verdicts`."""
    lo, hi = config.setup_coherent_range
    sm = setup_monitoring_ratio(profile)
    return dict(zip(profile["npi"].astype(str), (sm >= lo) & (sm <= hi)))


def _rpm_allowed_map(profile: pd.DataFrame) -> dict[str, float]:
    """Per-NPI estimated RPM Medicare allowed dollars (rough dossier figure)."""
    total = sum(profile[f"srvcs_{c}"] * rc.allowed_amount
                for c, rc in RPM_CODES.items())
    return dict(zip(profile["npi"].astype(str), total))


def _classify(t1: list[str], t2: list[str], is_hard: bool,
              coherent: bool) -> tuple[str, str]:
    """Resolve one NPI's flags into a (status, basis) verdict."""
    dims = set(t2)
    reasons: list[str] = []
    candidate = False

    if t1:
        candidate = True
        reasons.append(f"Tier 1 impossibility ({', '.join(sorted(t1))})")
    if is_hard:
        candidate = True
        reasons.append("hard flag: ineligible referrer")
    for dim in sorted(dims & _STANDALONE_DIMS):
        candidate = True
        label = ("implausible specialty for RPM"
                 if dim == "specialty_implausible"
                 else "trend_onset (stood-up operation)")
        reasons.append(label)

    ordinary = dims & _ORDINARY_DIMS
    if coherent:
        # Legit-high-utilizer guard: coherent ratios neutralise the volume signal.
        ordinary = ordinary - {"volume"}
    if len(ordinary) >= 2:
        candidate = True
        reasons.append(f"convergence of Tier 2 dimensions ({', '.join(sorted(ordinary))})")

    if candidate:
        return "case_candidate", "; ".join(reasons)
    if dims:
        note = f"single Tier 2 dimension ({', '.join(sorted(dims))})"
        if coherent and "volume" in dims:
            note += " — volume outlier with coherent ratios; legit-high-utilizer guard applied, not escalated"
        return "lead", note
    return "clear", ""


def verdicts(tier1: pd.DataFrame, tier2: pd.DataFrame, hard: pd.DataFrame,
             profile: pd.DataFrame, vintage: int,
             config: DetectionConfig) -> pd.DataFrame:
    """Resolve all flags into one per-NPI verdict table."""
    setup_ok = _setup_coherence_map(profile, config)
    allowed = _rpm_allowed_map(profile)

    def _per_npi(df: pd.DataFrame) -> dict[str, list[str]]:
        if df.empty:
            return {}
        return (df.groupby("npi")["check"]
                .apply(lambda s: sorted(set(s))).to_dict())

    t1map, t2map = _per_npi(tier1), _per_npi(tier2)
    hardset = set(hard["npi"].astype(str)) if not hard.empty else set()

    counts: dict[str, int] = {}
    for df in (tier1, tier2, hard):
        if not df.empty:
            for npi, n in df["npi"].astype(str).value_counts().items():
                counts[npi] = counts.get(npi, 0) + int(n)

    npis = sorted(set(t1map) | set(t2map) | hardset)
    rows = []
    for npi in npis:
        t1c, t2d = t1map.get(npi, []), t2map.get(npi, [])
        is_hard = npi in hardset
        # Coherent = sane setup/monitoring AND not an add-on-ratio or
        # setup-rate outlier (incoherent internal billing).
        coherent = (setup_ok.get(npi, True)
                    and "addon_ratio" not in t2d and "setup_rate" not in t2d)
        status, basis = _classify(t1c, t2d, is_hard, coherent)
        rows.append({
            "npi": npi, "status": status, "basis": basis,
            "tier1_checks": t1c, "tier2_dimensions": t2d,
            "hard_flag": is_hard, "n_flags": counts.get(npi, 0),
            "estimated_rpm_allowed": round(allowed.get(npi, 0.0), 2),
        })
    return pd.DataFrame(rows, columns=VERDICT_COLUMNS)


def detect(world, prior_world=None,
           config: DetectionConfig | None = None) -> DetectionResult:
    """Run the full Layer 2 pipeline over a `World`.

    `prior_world` (the preceding vintage) enables the trend dimension.
    """
    config = config or DetectionConfig()
    prior_ps = prior_world.provider_service if prior_world is not None else None

    profile = build_rpm_profile(world.provider_service)
    t1 = run_tier1(world.provider_service, world.vintage, config)
    t2 = run_tier2(world.provider_service, world.nppes, world.vintage,
                   config, prior_provider_service=prior_ps)
    hard = check_referral_eligibility(world.dmepos, world.order_referring,
                                      world.vintage)
    v = verdicts(t1, t2, hard, profile, world.vintage, config)
    return DetectionResult(vintage=world.vintage, profile=profile,
                           tier1=t1, tier2=t2, hard=hard, verdicts=v)
