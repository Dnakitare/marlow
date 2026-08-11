#!/usr/bin/env python3
"""Pull real CMS data for the four assumption checks, via the data-api.

Strategy (Data Sources doc §6, Phase A): resolve dataset distributions from the
live CMS catalog at runtime — no hardcoded URLs — then pull the Physician &
Other Practitioners file *filtered to the four RPM codes*. That is a few tens of
thousands of rows instead of the ~10M-row full file, so the RPM checks
(Assumptions 2–4) run on complete real data without a multi-GB download. The
DMEPOS files are pulled as small schema samples — Assumption 1 is a column check.

Output: CSVs in data/raw/.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from marlow.ingestion.catalog import fetch_catalog, parse_catalog  # noqa: E402
from marlow.reference import CCM_CODES, RPM_CODES  # noqa: E402

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"
PAGE_SIZE = 5000

# Exact catalog titles (resolved live; only the titles are constant, not URLs).
PHYS_TITLE = "Medicare Physician & Other Practitioners - by Provider and Service"
DME_RFR_TITLE = ("Medicare Durable Medical Equipment, Devices & Supplies - "
                 "by Referring Provider and Service")
DME_SUP_TITLE = ("Medicare Durable Medical Equipment, Devices & Supplies - "
                 "by Supplier and Service")


def _get_json(url: str, *, timeout: int = 180, retries: int = 3) -> list[dict]:
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "marlow-pull/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            print(f"    retry {attempt + 1} after error: {exc}")
            time.sleep(3 * (attempt + 1))
    return []


def _entry(catalog_entries, exact_title: str):
    for e in catalog_entries:
        if e.title == exact_title:
            return e
    raise LookupError(f"No catalog dataset titled exactly '{exact_title}'")


def _api_distributions(entry) -> list:
    """API distributions (newest first) — those whose URL is a data-api endpoint."""
    return [d for d in entry.distributions if "data-api" in d.download_url]


def _vintage_year(title: str) -> str:
    """Extract the data year from a distribution title like '... : 2024-12-01'."""
    tail = title.split(":")[-1].strip()
    return tail[:4] if tail[:4].isdigit() else "unknown"


def _latest_per_vintage(distributions: list) -> list:
    """One distribution per distinct vintage year (CMS lists several endpoints
    for the same vintage), newest year first."""
    seen: dict[str, object] = {}
    for d in distributions:                     # already newest-first
        seen.setdefault(_vintage_year(d.title), d)
    return [seen[y] for y in sorted(seen, reverse=True)]


def pull_filtered(api_url: str, column: str, value: str) -> list[dict]:
    """Pull every row matching one column filter, paginating the data-api."""
    rows, offset = [], 0
    while True:
        query = urllib.parse.urlencode(
            {"size": PAGE_SIZE, "offset": offset, f"filter[{column}]": value})
        page = _get_json(f"{api_url}?{query}")
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
    return rows


def pull_code_family(api_url: str, codes, out_path: pathlib.Path) -> pathlib.Path:
    """Pull every row for a set of HCPCS codes from one Physician & Service
    vintage -> CSV."""
    all_rows: list[dict] = []
    for code in codes:
        rows = pull_filtered(api_url, "HCPCS_Cd", code)
        print(f"    {code}: {len(rows):,} rows")
        all_rows.extend(rows)
    pd.DataFrame(all_rows).to_csv(out_path, index=False)
    print(f"  -> {out_path}  ({len(all_rows):,} rows total)")
    return out_path


def pull_rpm_vintage(api_url: str, label: str) -> pathlib.Path:
    """Pull the four RPM codes for one Physician & Service vintage."""
    return pull_code_family(api_url, list(RPM_CODES), RAW / f"phys_rpm_{label}.csv")


def pull_sample(api_url: str, out_name: str, n: int = 300) -> pathlib.Path:
    rows = _get_json(f"{api_url}?size={n}&offset=0")
    out = RAW / out_name
    pd.DataFrame(rows).to_csv(out, index=False)
    print(f"  -> {out}  ({len(rows):,} sample rows)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ccm", action="store_true",
                        help="pull the CCM/PCM codes instead of RPM + DMEPOS")
    parser.add_argument("--vintages", type=int, default=3,
                        help="how many recent vintages to pull (default 3)")
    args = parser.parse_args()

    RAW.mkdir(parents=True, exist_ok=True)
    print("Resolving datasets from the live CMS catalog...")
    entries = parse_catalog(fetch_catalog())
    phys = _latest_per_vintage(_api_distributions(_entry(entries, PHYS_TITLE)))
    if not phys:
        print("No Physician & Service vintages found in the catalog.")
        return 1

    if args.ccm:
        for dist in phys[:args.vintages]:
            year = _vintage_year(dist.title)
            print(f"\nPhysician & Service vintage {year} — CCM/PCM codes:")
            print(f"  {dist.download_url}")
            pull_code_family(dist.download_url, list(CCM_CODES),
                             RAW / f"phys_ccm_{year}.csv")
        print("\nDone. Files in data/raw/.")
        return 0

    # Default: RPM (recent vintages) + DMEPOS schema samples.
    if len(phys) < 2:
        print("Expected >=2 Physician & Service vintages; got", len(phys))
        return 1
    for dist in phys[:args.vintages]:
        year = _vintage_year(dist.title)
        print(f"\nPhysician & Service vintage {year}: {dist.download_url}")
        pull_rpm_vintage(dist.download_url, year)

    # DMEPOS — schema samples (Assumption 1 is a column check).
    print("\nDMEPOS by Referring Provider and Service — schema sample:")
    rfr = _api_distributions(_entry(entries, DME_RFR_TITLE))[0]
    print(f"  {rfr.download_url}")
    pull_sample(rfr.download_url, "dmepos_rfrhpr_sample.csv")

    print("\nDMEPOS by Supplier and Service — schema sample:")
    sup = _api_distributions(_entry(entries, DME_SUP_TITLE))[0]
    print(f"  {sup.download_url}")
    pull_sample(sup.download_url, "dmepos_suphpr_sample.csv")

    print("\nDone. Files in data/raw/.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
