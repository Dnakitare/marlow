#!/usr/bin/env python3
"""Multi-year backtest — is the escalated-network yield renewable or one-and-done?

Runs the IDENTICAL national pipeline that produced the CY2024 result (Tier 1
impossibility checks -> reassignment clusters -> Guard A/B escalation ->
connected-component dedup into distinct networks) separately on CY2022, CY2023
and CY2024, then cross-references the escalated networks by NPI across years.

Measurement only — no detection logic, threshold, guard, or ceiling is changed.
The reassignment edge is a *current* snapshot (CMS publishes no historical
reassignment list); applying it to earlier flag-years assumes billing-org
relationships are roughly stable — a caveat carried into FINDINGS_BACKTEST.md.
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
YEARS = (2022, 2023, 2024)
# Optional cohort to track year over year. Deliberately NOT in version control:
# it holds live NPIs of real, identifiable providers, and this repository
# publishes the method, not accusations against named parties. To enable it
# locally, write {"npis": ["...", "..."]} to data/raw/cohort.json.
COHORT_FILE = RAW / "cohort.json"
_BAR = "=" * 74


def load_cohort() -> set[str]:
    if not COHORT_FILE.exists():
        return set()
    return set(json.loads(COHORT_FILE.read_text()).get("npis", []))


def _get_json(url: str, *, timeout: int = 60, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "marlow-bt/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def pull_reassignment(npis: set[str]) -> dict:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    missing = sorted(npis - set(cache))
    if missing:
        matches = find_datasets(parse_catalog(fetch_catalog()),
                                "Revalidation Reassignment List")
        api = next(d.download_url for d in matches[0].distributions
                   if "data-api" in d.download_url)
        print(f"Pulling reassignment for {len(missing)} uncached NPIs...")
        for i, npi in enumerate(missing, start=1):
            q = urllib.parse.urlencode({"filter[Individual NPI]": npi})
            rows = _get_json(f"{api}?{q}")
            cache[npi] = [[r.get("Group PAC ID", ""), r.get("Group Legal Business Name", ""),
                           int(r.get("Group Reassignments and Physician Assistants") or 0),
                           r.get("Record Type", "")]
                          for r in rows if r.get("Group PAC ID")]
            if i % 25 == 0:
                CACHE.write_text(json.dumps(cache))
        CACHE.write_text(json.dumps(cache))
    return cache


def _reassignment_frame(cache: dict, npis: set[str]) -> pd.DataFrame:
    rows = [{schema.REASGN_NPI: n, schema.REASGN_GROUP_PACID: g,
             schema.REASGN_GROUP_NAME: nm, schema.REASGN_GROUP_SIZE: s,
             schema.REASGN_RECORD_TYPE: rt}
            for n in npis for g, nm, s, rt in cache.get(n, [])]
    return pd.DataFrame(rows)


def _per_npi(*frames: pd.DataFrame) -> tuple[dict, dict]:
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


def _connected_networks(escalated: list) -> list[set]:
    """Distinct networks: flagged providers linked if they co-appear in an
    escalated cluster -> connected components (union-find)."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    for a in escalated:
        members = list(a.cluster.flagged_members)
        for m in members[1:]:
            parent[find(m)] = find(members[0])
    comps: dict[str, set] = {}
    for a in escalated:
        for m in a.cluster.flagged_members:
            comps.setdefault(find(m), set()).add(m)
    return list(comps.values())


def run_year(year: int, cache: dict, config: DetectionConfig) -> dict:
    rpm = pd.read_csv(RAW / f"phys_rpm_{year}.csv", dtype=str, low_memory=False)
    ccm = pd.read_csv(RAW / f"phys_ccm_{year}.csv", dtype=str, low_memory=False)
    ccm_profile = build_code_profile(ccm, CCM_ORDER)
    t1 = pd.concat([
        run_tier1(rpm, year, config),
        flags_frame(check_time_impossibility(ccm_profile, CCM_TIME_MINUTES,
                                             year, config, family="CCM")),
    ], ignore_index=True)
    flagged = set(t1["npi"])
    universe = set(build_rpm_profile(rpm)["npi"]) | set(ccm_profile["npi"])
    base_rate = len(flagged) / len(universe)

    score = {}
    for r in t1.itertuples():
        if r.check in ("clinical_time_impossibility", "device_supply_ceiling"):
            score[r.npi] = max(score.get(r.npi, 0.0), float(r.score))

    clusters = build_clusters(_reassignment_frame(cache, flagged), flagged)
    assessments = escalate_clusters(clusters, base_rate, config)
    escalated = [a for a in assessments if a.status == "case_candidate"]
    networks = _connected_networks(escalated)
    two_flagged = {frozenset(a.cluster.flagged_members) for a in assessments
                   if a.status == "lead" and a.cluster.flagged_count == 2}
    guard_a = sum(1 for a in assessments
                  if a.status == "lead" and "base rate" in a.basis)
    exposure, state = _per_npi(rpm, ccm)
    return {
        "year": year, "flagged": flagged, "universe": len(universe),
        "base_rate": base_rate, "rpm_n": t1[t1.tier == "tier1"]["npi"].nunique(),
        "by_check": t1.groupby("check")["npi"].nunique().to_dict(),
        "score": score, "networks": networks, "escalated": escalated,
        "two_flagged": two_flagged, "guard_a": guard_a,
        "exposure": exposure, "state": state,
    }


def _net_summary(members: set, yr: dict) -> dict:
    lead = max((yr["score"].get(n, 0.0) for n in members), default=0.0)
    return {
        "members": sorted(members), "lead": lead,
        "exposure": sum(yr["exposure"].get(n, 0.0) for n in members),
        "states": sorted({yr["state"].get(n, "??") for n in members}),
    }


def main() -> int:
    config = DetectionConfig()
    print(_BAR)
    print("MARLOW — 3-year backtest  |  identical national pipeline  |  CY2022-2024")
    print(_BAR)

    # Phase 1: Tier 1 for every year, to gather the full flagged NPI set.
    prelim = {}
    for y in YEARS:
        rpm = pd.read_csv(RAW / f"phys_rpm_{y}.csv", dtype=str, low_memory=False)
        ccm = pd.read_csv(RAW / f"phys_ccm_{y}.csv", dtype=str, low_memory=False)
        cp = build_code_profile(ccm, CCM_ORDER)
        t1 = pd.concat([run_tier1(rpm, y, config),
                        flags_frame(check_time_impossibility(cp, CCM_TIME_MINUTES,
                                                             y, config, family="CCM"))],
                       ignore_index=True)
        prelim[y] = set(t1["npi"])
    cache = pull_reassignment(set().union(*prelim.values()))

    # Phase 2: full pipeline per year.
    results = {y: run_year(y, cache, config) for y in YEARS}

    for y in YEARS:
        r = results[y]
        print(f"\n{_BAR}\nCY{y}\n{_BAR}")
        print(f"  Tier 1 impossibility-flagged: {len(r['flagged'])} NPIs of "
              f"{r['universe']:,} billers ({r['base_rate']:.3%})  "
              f"by check: {r['by_check']}")
        print(f"  Escalated networks (connected-component): {len(r['networks'])}")
        for i, members in enumerate(r["networks"], start=1):
            s = _net_summary(members, r)
            best_p = min((a.p_value for a in r["escalated"]
                          if set(a.cluster.flagged_members) & members), default=1.0)
            print(f"    Network {i}: {len(s['members'])} providers, "
                  f"lead {s['lead']:.1f}x, p={best_p:.1e}, "
                  f"~${s['exposure']:,.0f}, states {s['states']}")
            print(f"      members: {s['members']}")
        print(f"  Two-flagged partial networks: {len(r['two_flagged'])}")
        print(f"  Individual flagged, not networked: "
              f"{len(r['flagged']) - sum(len(n) for n in r['networks']) - sum(len(s) for s in r['two_flagged'])}")
        print(f"  Guard A suppressions: {r['guard_a']}")

    # Phase 3: cross-year renewability.
    print(f"\n{_BAR}\nCROSS-YEAR — renewability\n{_BAR}")
    net_npis = {y: set().union(*results[y]["networks"]) if results[y]["networks"]
                else set() for y in YEARS}
    for y in YEARS:
        print(f"  CY{y} escalated-network NPIs: {sorted(net_npis[y])}")
    all_net = set().union(*net_npis.values())
    print(f"\n  Distinct NPIs ever in an escalated network: {len(all_net)}")
    for npi in sorted(all_net):
        yrs = [y for y in YEARS if npi in net_npis[y]]
        print(f"    {npi}: escalated in {yrs}")

    cohort = load_cohort()
    if cohort:
        print("\n  Tracked cohort across years (Tier 1 flag + multiple):")
        for npi in sorted(cohort):
            row = []
            for y in YEARS:
                sc = results[y]["score"].get(npi)
                row.append(f"CY{y}: {sc:.1f}x" if sc else f"CY{y}: not flagged")
            print(f"    {npi}: " + "  |  ".join(row))
    else:
        print(f"\n  No tracked cohort ({COHORT_FILE.name} absent) — skipping.")
    print(_BAR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
