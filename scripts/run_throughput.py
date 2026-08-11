#!/usr/bin/env python3
"""National throughput — how many [ORG-A]-grade clusters exist per year.

Scales the EXISTING validated pipeline (no logic, threshold, or guard change)
across all states on real CY2024 data and measures the funnel. The pipeline is
national by construction (SPEC §10): the Tier 1 flag set is tiny nationally and
reassignment clusters span states — so the per-state view here is a cut of one
national run, not a separate run.

SPEC §3 framing: every figure is a candidate count / triage estimate, never an
audited finding.
"""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import pandas as pd  # noqa: E402

from marlow import schema  # noqa: E402
from marlow.detection.config import DetectionConfig  # noqa: E402
from marlow.detection.flags import flags_frame  # noqa: E402
from marlow.detection.profile import build_code_profile, build_rpm_profile  # noqa: E402
from marlow.detection.tier1 import check_time_impossibility, run_tier1  # noqa: E402
from marlow.ingestion.catalog import fetch_catalog, find_datasets, parse_catalog  # noqa: E402
from marlow.network import build_clusters, escalate_clusters  # noqa: E402
from marlow.reference import CCM_ORDER, CCM_TIME_MINUTES  # noqa: E402

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"
CACHE = RAW / "reassignment_slice.json"
VINTAGE = 2024
_BAR = "=" * 74


def _get_json(url: str, *, timeout: int = 60, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "marlow-tp/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def reassignment_for(npis: list[str]) -> pd.DataFrame:
    """Load cached Part B reassignment for the flagged NPIs; pull any missing."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    missing = [n for n in npis if n not in cache]
    if missing:
        matches = find_datasets(parse_catalog(fetch_catalog()),
                                "Revalidation Reassignment List")
        api = next(d.download_url for d in matches[0].distributions
                   if "data-api" in d.download_url)
        print(f"Pulling reassignment for {len(missing)} uncached NPIs...")
        for npi in missing:
            q = urllib.parse.urlencode({"filter[Individual NPI]": npi})
            rows = _get_json(f"{api}?{q}")
            cache[npi] = [[r.get("Group PAC ID", ""), r.get("Group Legal Business Name", ""),
                           int(r.get("Group Reassignments and Physician Assistants") or 0),
                           r.get("Record Type", "")]
                          for r in rows if r.get("Group PAC ID")]
        CACHE.write_text(json.dumps(cache))
    rows = [{schema.REASGN_NPI: n, schema.REASGN_GROUP_PACID: g,
             schema.REASGN_GROUP_NAME: nm, schema.REASGN_GROUP_SIZE: s,
             schema.REASGN_RECORD_TYPE: rt}
            for n in npis for g, nm, s, rt in cache.get(n, [])]
    return pd.DataFrame(rows)


def _per_npi(*frames: pd.DataFrame) -> tuple[dict, dict]:
    """NPI -> (estimated time-code allowed $, state)."""
    parts = []
    for df in frames:
        npi = schema.require_column(df, schema.PS_NPI, schema.PS_ALIASES)
        srv = schema.require_column(df, schema.PS_TOT_SRVCS, schema.PS_ALIASES)
        alw = schema.require_column(df, schema.PS_ALLOWED, schema.PS_ALIASES)
        st = schema.find_column(df, schema.PS_STATE, schema.PS_ALIASES)
        parts.append(pd.DataFrame({
            "npi": df[npi].astype(str),
            "dollars": (pd.to_numeric(df[srv], errors="coerce").fillna(0)
                        * pd.to_numeric(df[alw], errors="coerce").fillna(0)),
            "state": df[st].astype(str) if st else "??",
        }))
    allp = pd.concat(parts, ignore_index=True)
    return (allp.groupby("npi")["dollars"].sum().to_dict(),
            allp.groupby("npi")["state"].first().to_dict())


def _strength_bucket(mult: float) -> str:
    if mult >= 10:
        return ">=10x"
    if mult >= 5:
        return "5-10x"
    if mult >= 2:
        return "2-5x"
    return "<2x"


def main() -> int:
    config = DetectionConfig()
    rpm = pd.read_csv(RAW / "phys_rpm_2024.csv", dtype=str, low_memory=False)
    ccm = pd.read_csv(RAW / "phys_ccm_2024.csv", dtype=str, low_memory=False)

    print(_BAR)
    print(f"MARLOW — national throughput  |  CY{VINTAGE} real data  |  all states")
    print(_BAR)

    # Tier 1 — national, at current thresholds.
    rpm_t1 = run_tier1(rpm, VINTAGE, config)
    ccm_profile = build_code_profile(ccm, CCM_ORDER)
    ccm_t1 = flags_frame(check_time_impossibility(
        ccm_profile, CCM_TIME_MINUTES, VINTAGE, config, family="CCM"))
    all_t1 = pd.concat([rpm_t1, ccm_t1], ignore_index=True)
    flagged = sorted(set(all_t1["npi"]))
    universe = set(build_rpm_profile(rpm)["npi"]) | set(ccm_profile["npi"])
    base_rate = len(flagged) / len(universe)

    by_check = all_t1.groupby("check")["npi"].nunique().to_dict()
    print(f"\nTier 1 impossibility-flagged: {len(flagged)} NPIs of "
          f"{len(universe):,} time-code billers  (base rate {base_rate:.3%})")
    print(f"  RPM {rpm_t1['npi'].nunique()}, CCM {ccm_t1['npi'].nunique()}  "
          f"|  by check: {by_check}")

    # Layer 3 — reassignment clusters, current Guard A / Guard B.
    reassignment = reassignment_for(flagged)
    clusters = build_clusters(reassignment, set(flagged))
    assessments = escalate_clusters(clusters, base_rate, config)
    escalated = [a for a in assessments if a.status == "case_candidate"]
    leads = [a for a in assessments if a.status == "lead"]
    guard_a = [a for a in leads if "base rate" in a.basis]
    guard_b = [a for a in leads if "convergence floor" in a.basis]
    cleared = [a for a in assessments if a.status == "cleared"]

    print(f"\nReassignment clusters (>=1 flagged member): {len(clusters)}")
    print(f"  escalated (Guard B + Guard A pass) : {len(escalated)}")
    print(f"  held below Guard B floor (1-2 flagged): {len(guard_b)}")
    print(f"  held by Guard A (MSO / base-rate)  : {len(guard_a)}")
    print(f"  cleared by allowlist               : {len(cleared)}")

    exposure, state = _per_npi(rpm, ccm)
    # lead multiple per cluster = max impossibility over-ratio among its members.
    score_by_npi: dict[str, float] = {}
    for r in all_t1.itertuples():
        if r.check in ("clinical_time_impossibility", "device_supply_ceiling"):
            score_by_npi[r.npi] = max(score_by_npi.get(r.npi, 0.0), float(r.score))

    # Count NETWORKS, not Group PAC IDs. Flagged providers reassign to dozens
    # of billing groups each, so one network surfaces as many escalated Group
    # PAC IDs. Dedupe escalated clusters by their flagged-member set. (This is
    # a measurement correction, not a detection-logic change.)
    networks: dict[frozenset, list] = {}
    for a in escalated:
        networks.setdefault(frozenset(a.cluster.flagged_members), []).append(a)

    print(f"\n{_BAR}")
    print(f"ESCALATED — {len(escalated)} Group PAC IDs  ->  "
          f"{len(networks)} DISTINCT network(s)")
    print(_BAR)
    if len(escalated) != len(networks):
        print("  NOTE (reported, not adjusted): the escalated Group PAC IDs")
        print("  collapse to fewer distinct networks — the same flagged providers")
        print("  reassign to many billing groups. Throughput is counted as")
        print("  networks; exposure is summed once per network, not per PAC ID.\n")

    buckets: dict[str, int] = {}
    total_exposure = 0.0
    for i, (members_fs, group) in enumerate(networks.items(), start=1):
        members = sorted(members_fs)
        lead = max((score_by_npi.get(n, 0.0) for n in members), default=0.0)
        states = sorted({state.get(n, "??") for n in members})
        expo = sum(exposure.get(n, 0.0) for n in members)
        total_exposure += expo
        buckets[_strength_bucket(lead)] = buckets.get(_strength_bucket(lead), 0) + 1
        names = sorted({a.cluster.group_name for a in group})
        best_p = min(a.p_value for a in group)
        print(f"  Network {i}: {len(members)} flagged providers — "
              f"lead member {lead:.1f}x ceiling, best p={best_p:.1e}")
        print(f"    members: {members}   states {states}")
        print(f"    surfaces as {len(group)} Group PAC ID(s): {names}")
        print(f"    estimated exposure ~${expo:,.0f}")

    print(f"\n{_BAR}\nSTRENGTH DISTRIBUTION (distinct networks by lead multiple)\n{_BAR}")
    for label in (">=10x", "5-10x", "2-5x", "<2x"):
        print(f"  {label:>7} : {buckets.get(label, 0)}")
    states_spanned = sorted({s for fs in networks for n in fs
                             for s in [state.get(n, "??")]})
    print(f"\nEscalated networks span {len(states_spanned)} states: {states_spanned}")
    print(f"Total estimated exposure across distinct networks: ~${total_exposure:,.0f}")
    print("(Triage estimate from public aggregate allowed amounts — SPEC §3; "
          "NOT an audited overpayment.)")
    print(_BAR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
