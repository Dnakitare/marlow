#!/usr/bin/env python3
"""Connective-edge probe — measurement only, NOT a graph build.

Before committing to the Layer 3 redesign, measure whether connective edges show
real structure among flagged providers or just noise. Uses one cheap public CMS
source: the Revalidation Reassignment List (Part B reassignment — individual NPI
-> the group/organisation it reassigns Medicare billing to).

Method:
  1. Flagged set  = Tier 1 impossibility NPIs on real CY2024 RPM data.
  2. Baseline pool = a random sample of other RPM billers.
  3. Pull each NPI's reassignment Group PAC IDs from the CMS data-api.
  4. Measure: do flagged NPIs share a reassignment group with each other more
     than a random same-size set of RPM billers would (an empirical null)?
     Big legit groups (hospitals) connect everyone, so the meaningful signal is
     sharing a *small* group.

No entity resolution, no 50-state data, no graph. Just joins on PECOS IDs.
"""
from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from marlow.detection.profile import RPM_ORDER, build_rpm_profile  # noqa: E402
from marlow.detection.tier1 import run_tier1  # noqa: E402

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"
CACHE = RAW / "reassignment_probe.json"
REASSIGN_UUID = "20f51cff-4137-4f3a-b6b7-bfc9ad57983b"  # Revalidation Reassignment List
API = f"https://data.cms.gov/data-api/v1/dataset/{REASSIGN_UUID}/data"
BASELINE_N = 500
SMALL_GROUP_MAX = 50          # a "small" reassignment group (not a hospital system)
NULL_DRAWS = 4000
_BAR = "=" * 74


def _get_json(url: str, *, timeout: int = 60, retries: int = 4) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "marlow-probe/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    return []


def pull_reassignment(npis: list[str], cache: dict) -> dict:
    """NPI -> list of [group_pac_id, group_size, record_type]. Cached on disk."""
    missing = [n for n in npis if n not in cache]
    print(f"Reassignment pull: {len(cache)} cached, {len(missing)} to fetch.")
    for i, npi in enumerate(missing, start=1):
        q = urllib.parse.urlencode({"filter[Individual NPI]": npi})
        rows = _get_json(f"{API}?{q}")
        cache[npi] = [
            [r.get("Group PAC ID", ""),
             int(r.get("Group Reassignments and Physician Assistants") or 0),
             r.get("Record Type", "")]
            for r in rows if r.get("Group PAC ID")
        ]
        if i % 50 == 0:
            print(f"  fetched {i}/{len(missing)}")
            CACHE.write_text(json.dumps(cache))
    CACHE.write_text(json.dumps(cache))
    return cache


def npi_groups(cache: dict, npis: list[str]) -> dict[str, set[str]]:
    return {n: {g for g, _sz, _rt in cache.get(n, [])} for n in npis}


def group_sizes(cache: dict) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for recs in cache.values():
        for g, sz, _rt in recs:
            sizes[g] = max(sizes.get(g, 0), sz)
    return sizes


def shared_count(groups: dict[str, set[str]], sizes: dict[str, int],
                 small_only: bool) -> int:
    """How many NPIs in `groups` share a reassignment group with another."""
    members: Counter = Counter()
    for gs in groups.values():
        for g in gs:
            members[g] += 1
    shared = {g for g, c in members.items() if c >= 2}
    if small_only:
        shared = {g for g in shared if sizes.get(g, 10**9) <= SMALL_GROUP_MAX}
    return sum(1 for gs in groups.values() if gs & shared)


def main() -> int:
    print(_BAR)
    print("CONNECTIVE-EDGE PROBE — Part B reassignment structure among flagged NPIs")
    print(_BAR)

    df = pd.read_csv(RAW / "phys_rpm_2024.csv", dtype=str, low_memory=False)
    flagged = sorted(set(run_tier1(df, 2024)["npi"]))
    profile = build_rpm_profile(df)
    has_rpm = sum(profile[f"srvcs_{c}"] for c in RPM_ORDER) > 0
    universe = sorted(set(profile.loc[has_rpm, "npi"]))
    rng = np.random.default_rng(42)
    pool = [n for n in universe if n not in set(flagged)]
    baseline = sorted(rng.choice(pool, size=min(BASELINE_N, len(pool)),
                                 replace=False).tolist())
    print(f"RPM universe: {len(universe):,}  |  Tier 1 flagged: {len(flagged)}  "
          f"|  baseline sample: {len(baseline)}")

    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    cache = pull_reassignment(flagged + baseline, cache)
    sizes = group_sizes(cache)

    flagged_groups = npi_groups(cache, flagged)
    findable = sum(1 for g in flagged_groups.values() if g)
    print(f"\nFlagged NPIs with any reassignment record: {findable}/{len(flagged)}")
    print("(organisation NPIs do not reassign — they are absent by construction.)")

    obs_any = shared_count(flagged_groups, sizes, small_only=False)
    obs_small = shared_count(flagged_groups, sizes, small_only=True)

    # Empirical null: random same-size draws from the baseline pool.
    base_groups_all = npi_groups(cache, baseline)
    base_keys = list(base_groups_all)
    null_any, null_small = [], []
    for _ in range(NULL_DRAWS):
        draw = rng.choice(base_keys, size=len(flagged), replace=False)
        sub = {n: base_groups_all[n] for n in draw}
        null_any.append(shared_count(sub, sizes, small_only=False))
        null_small.append(shared_count(sub, sizes, small_only=True))
    null_any = np.array(null_any)
    null_small = np.array(null_small)

    print(f"\n{_BAR}\nRESULT  (flagged n={len(flagged)})\n{_BAR}")
    for label, obs, null in [("share ANY reassignment group", obs_any, null_any),
                             (f"share a SMALL group (<={SMALL_GROUP_MAX})", obs_small, null_small)]:
        p = float((null >= obs).mean())
        print(f"\n  Flagged NPIs that {label}: {obs}")
        print(f"    random RPM baseline: mean {null.mean():.1f}, "
              f"95th pctile {np.percentile(null, 95):.0f}, max {null.max()}")
        print(f"    p-value (chance of >= {obs} at random): {p:.4f}  "
              f"-> {'ABOVE chance' if p < 0.05 else 'within noise'}")

    # The shared small groups themselves.
    members: Counter = Counter()
    for gs in flagged_groups.values():
        for g in gs:
            members[g] += 1
    small_shared = sorted(((g, c, sizes.get(g, 0)) for g, c in members.items()
                           if c >= 2 and sizes.get(g, 10**9) <= SMALL_GROUP_MAX),
                          key=lambda x: -x[1])
    if small_shared:
        print(f"\n  Small groups shared by multiple flagged NPIs:")
        for g, c, sz in small_shared:
            print(f"    group {g}: {c} flagged NPIs (group has {sz} total)")
    print(_BAR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
