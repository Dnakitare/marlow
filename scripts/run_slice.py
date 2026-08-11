#!/usr/bin/env python3
"""Minimal end-to-end slice — real CY2024 data -> one reassignment-cluster dossier.

The thinnest path under the Layer 3 reassignment design (SPEC §7, §10):

    Tier 1 impossibility checks (RPM + CCM)  ->  node flags
    Part B reassignment                      ->  SHARES_GROUP_PACID clusters
    Guard A (allowlist + Poisson excess) + Guard B (>=N flagged)  ->  escalation
    ->  one dossier on the top escalated cluster.

Scope: the national Tier 1 flag set across RPM + CCM time-codes (already tiny —
no state-scoping needed; reassignment clusters span states). The per-provider
impossibility math is the spine; the cluster corroborates.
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
from marlow.network.dossier import MemberEvidence, render_dossier  # noqa: E402
from marlow.reference import CCM_ORDER, CCM_TIME_MINUTES  # noqa: E402

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"
CACHE = RAW / "reassignment_slice.json"
VINTAGE = 2024
_BAR = "=" * 74


def _get_json(url: str, *, timeout: int = 60, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "marlow-slice/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def _resolve_reassignment_api() -> str:
    """Resolve the Revalidation Reassignment List data-api URL from the live
    catalog — no hardcoded URLs (DATA_SOURCES.md §0)."""
    matches = find_datasets(parse_catalog(fetch_catalog()), "Revalidation Reassignment List")
    if not matches:
        raise LookupError("Revalidation Reassignment List not found in the CMS catalog")
    for dist in matches[0].distributions:
        if "data-api" in dist.download_url:
            return dist.download_url
    raise LookupError("No API distribution for the Revalidation Reassignment List")


def pull_reassignment(npis: list[str]) -> dict:
    """NPI -> [[group_pac_id, group_name, group_size, record_type], ...]. Cached."""
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    missing = [n for n in npis if n not in cache]
    if missing:
        api = _resolve_reassignment_api()
        print(f"Pulling Part B reassignment for {len(missing)} flagged NPIs...")
        for i, npi in enumerate(missing, start=1):
            q = urllib.parse.urlencode({"filter[Individual NPI]": npi})
            rows = _get_json(f"{api}?{q}")
            cache[npi] = [
                [r.get("Group PAC ID", ""), r.get("Group Legal Business Name", ""),
                 int(r.get("Group Reassignments and Physician Assistants") or 0),
                 r.get("Record Type", "")]
                for r in rows if r.get("Group PAC ID")
            ]
            if i % 25 == 0:
                print(f"  {i}/{len(missing)}")
                CACHE.write_text(json.dumps(cache))
        CACHE.write_text(json.dumps(cache))
    return {n: cache[n] for n in npis}


def _reassignment_frame(cache: dict) -> pd.DataFrame:
    rows = []
    for npi, recs in cache.items():
        for gid, name, size, rtype in recs:
            rows.append({
                schema.REASGN_NPI: npi, schema.REASGN_GROUP_PACID: gid,
                schema.REASGN_GROUP_NAME: name, schema.REASGN_GROUP_SIZE: size,
                schema.REASGN_RECORD_TYPE: rtype,
            })
    return pd.DataFrame(rows)


def _exposure_and_specialty(*frames: pd.DataFrame) -> tuple[dict, dict]:
    parts = []
    for df in frames:
        npi = schema.require_column(df, schema.PS_NPI, schema.PS_ALIASES)
        srv = schema.require_column(df, schema.PS_TOT_SRVCS, schema.PS_ALIASES)
        alw = schema.require_column(df, schema.PS_ALLOWED, schema.PS_ALIASES)
        typ = schema.find_column(df, schema.PS_PROVIDER_TYPE, schema.PS_ALIASES)
        d = pd.DataFrame({
            "npi": df[npi].astype(str),
            "dollars": (pd.to_numeric(df[srv], errors="coerce").fillna(0)
                        * pd.to_numeric(df[alw], errors="coerce").fillna(0)),
            "specialty": df[typ].astype(str) if typ else "Unknown",
        })
        parts.append(d)
    allp = pd.concat(parts, ignore_index=True)
    return (allp.groupby("npi")["dollars"].sum().to_dict(),
            allp.groupby("npi")["specialty"].first().to_dict())


def main() -> int:
    config = DetectionConfig()
    rpm = pd.read_csv(RAW / "phys_rpm_2024.csv", dtype=str, low_memory=False)
    ccm = pd.read_csv(RAW / "phys_ccm_2024.csv", dtype=str, low_memory=False)

    print(_BAR)
    print(f"MARLOW — end-to-end slice  |  CY{VINTAGE} real data  |  one dossier")
    print(_BAR)

    # ----- node flags: Tier 1 impossibility checks (RPM + CCM) ------------
    rpm_t1 = run_tier1(rpm, VINTAGE, config)
    ccm_profile = build_code_profile(ccm, CCM_ORDER)
    ccm_t1 = flags_frame(check_time_impossibility(
        ccm_profile, CCM_TIME_MINUTES, VINTAGE, config, family="CCM"))
    all_t1 = pd.concat([rpm_t1, ccm_t1], ignore_index=True)
    flagged = set(all_t1["npi"])

    universe = set(build_rpm_profile(rpm)["npi"]) | set(ccm_profile["npi"])
    base_rate = len(flagged) / len(universe)
    print(f"Tier 1 impossibility-flagged: {len(flagged)} NPIs "
          f"(RPM {rpm_t1['npi'].nunique()}, CCM {ccm_t1['npi'].nunique()}) "
          f"of {len(universe):,} time-code billers — base rate {base_rate:.3%}")

    # ----- Layer 3: reassignment clusters --------------------------------
    cache = pull_reassignment(sorted(flagged))
    reassignment = _reassignment_frame(cache)
    clusters = build_clusters(reassignment, flagged)
    assessments = escalate_clusters(clusters, base_rate, config)

    escalated = [a for a in assessments if a.status == "case_candidate"]
    guard_a_held = [a for a in assessments
                    if a.status == "lead" and "base rate" in a.basis]
    guard_b_below = [a for a in assessments
                     if a.status == "lead" and "convergence floor" in a.basis]
    print(f"\nClusters built (>=1 flagged member): {len(clusters)}")
    print(f"  escalated to case candidate : {len(escalated)}")
    print(f"  held by Guard A (MSO/base-rate): {len(guard_a_held)}")
    print(f"  below Guard B floor          : {len(guard_b_below)}")
    print(f"  cleared by allowlist         : "
          f"{sum(1 for a in assessments if a.status == 'cleared')}")

    if not escalated:
        print("\nNo cluster escalated. Slice complete (no dossier).")
        return 0

    # ----- the dossier: top escalated cluster ----------------------------
    top = escalated[0]
    exposure, specialty = _exposure_and_specialty(rpm, ccm)
    flag_expl: dict[str, list] = {}
    for r in all_t1.itertuples():
        flag_expl.setdefault(r.npi, []).append((r.check, r.explanation))

    members = [
        MemberEvidence(
            npi=npi, specialty=specialty.get(npi, "Unknown"),
            flags=tuple(flag_expl.get(npi, [])),
            estimated_allowed=exposure.get(npi, 0.0),
        )
        for npi in top.cluster.flagged_members
    ]
    members.sort(key=lambda m: m.estimated_allowed, reverse=True)
    print()
    print(render_dossier(top, members, vintage=VINTAGE, base_rate=base_rate))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
