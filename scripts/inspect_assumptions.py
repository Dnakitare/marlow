#!/usr/bin/env python3
"""Settle the four data assumptions (spec §8).

Three modes:

  --synthetic                Run all four inspectors against the synthetic
                             harness. Proves the inspection logic works now,
                             before any real download.

  --catalog                  Resolve the *current* distribution URLs from the
                             live data.cms.gov catalog (network). URLs are
                             never hardcoded — see the Data Sources doc §0.

  --physician-service PATH [--physician-service-prior PATH]
  --dmepos PATH [--dmepos-supplier PATH]
                             Run the inspectors against real downloaded CSVs.
                             Whichever files you pass, the matching assumptions
                             run.

Examples:
    python scripts/inspect_assumptions.py --synthetic
    python scripts/inspect_assumptions.py --catalog
    python scripts/inspect_assumptions.py --dmepos data/raw/dmepos_detailed.csv
"""
from __future__ import annotations

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from marlow.ingestion import (  # noqa: E402
    inspect_assumption_1,
    inspect_assumption_2,
    inspect_assumption_3,
    inspect_assumption_4,
)
from marlow.ingestion.catalog import DATASET_TITLE_HINTS  # noqa: E402
from marlow.ingestion.inspect import AssumptionResult, read_sample  # noqa: E402

_BAR = "=" * 74


def _print_result(r: AssumptionResult) -> None:
    print(f"\n[{r.status}]  Assumption {r.number}: {r.name}")
    print("-" * 74)
    print(f"  {r.summary}")
    if r.recommendation:
        print(f"  -> {r.recommendation}")
    for key, val in r.details.items():
        if key != "columns":
            print(f"     {key}: {val}")


def run_synthetic() -> int:
    """Run every inspector against synthetic data with planted patterns."""
    from marlow.synthetic import generate_dataset

    print(_BAR)
    print("ASSUMPTION INSPECTION — synthetic harness")
    print(_BAR)
    print("Synthetic files are built to the hoped-for CMS schema, so all four")
    print("assumptions should PASS. This validates the inspectors themselves.")

    ds = generate_dataset()
    v22, v23 = ds.v2022, ds.v2023

    results = [
        inspect_assumption_1(v23.dmepos),
        inspect_assumption_2(v23.provider_service),
        inspect_assumption_3(v22.provider_service, v23.provider_service),
        inspect_assumption_4(v23.provider_service, vintage=2023),
    ]
    for r in results:
        _print_result(r)

    failed = [r for r in results if r.passed is False]
    print(f"\n{_BAR}")
    print(f"{len(results) - len(failed)}/{len(results)} assumptions PASS on synthetic data.")
    print(_BAR)
    return 1 if failed else 0


def run_catalog() -> int:
    """Resolve current distribution URLs from the live CMS catalog."""
    from marlow.ingestion.catalog import fetch_catalog, find_datasets, parse_catalog

    print(_BAR)
    print("CMS CATALOG RESOLUTION — live query, no hardcoded URLs")
    print(_BAR)
    try:
        entries = parse_catalog(fetch_catalog())
    except Exception as exc:  # noqa: BLE001 — surface any network/parse failure
        print(f"\nCould not reach the CMS catalog: {exc}")
        print("Run with --synthetic to exercise the inspectors offline.")
        return 1

    print(f"\nCatalog returned {len(entries)} datasets. Matches per hint:\n")
    for key, hint in DATASET_TITLE_HINTS.items():
        matches = find_datasets(entries, hint)
        print(f"  {key}  (hint: '{hint}')  -> {len(matches)} match(es)")
        for entry in matches[:3]:
            print(f"     - {entry.title}  [modified {entry.modified or 'n/a'}]")
            for dist in entry.distributions[:2]:
                print(f"         {dist.media_type or 'file'}: {dist.download_url}")
    print(f"\n{_BAR}")
    print("Verify the matched titles before wiring a loader — CMS wording drifts.")
    print(_BAR)
    return 0


def run_real(args: argparse.Namespace) -> int:
    print(_BAR)
    print("ASSUMPTION INSPECTION — real CMS files")
    print(_BAR)
    results: list[AssumptionResult] = []

    if args.dmepos:
        supplier = read_sample(args.dmepos_supplier) if args.dmepos_supplier else None
        results.append(inspect_assumption_1(read_sample(args.dmepos), supplier))
    if args.physician_service:
        ps = read_sample(args.physician_service)
        results.append(inspect_assumption_2(ps))
        results.append(inspect_assumption_4(ps, vintage=args.vintage))
    if args.physician_service and args.physician_service_prior:
        results.append(inspect_assumption_3(
            read_sample(args.physician_service_prior),
            read_sample(args.physician_service)))

    if not results:
        print("\nNo input files given. Pass --dmepos / --physician-service, or")
        print("use --synthetic to run against the harness.")
        return 2
    for r in results:
        _print_result(r)
    print(f"\n{_BAR}")
    return 1 if any(r.passed is False for r in results) else 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--synthetic", action="store_true",
                   help="run inspectors against the synthetic harness")
    p.add_argument("--catalog", action="store_true",
                   help="resolve current distribution URLs from the CMS catalog")
    p.add_argument("--dmepos", help="path to DMEPOS Detailed (By Referring Provider) CSV")
    p.add_argument("--dmepos-supplier", help="path to DMEPOS by-Supplier CSV")
    p.add_argument("--physician-service", help="path to Physician & Other Practitioners CSV")
    p.add_argument("--physician-service-prior", help="path to the prior-vintage file")
    p.add_argument("--vintage", type=int, default=2023, help="vintage year of the data")
    args = p.parse_args()

    if args.synthetic:
        return run_synthetic()
    if args.catalog:
        return run_catalog()
    if args.dmepos or args.physician_service:
        return run_real(args)
    p.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
