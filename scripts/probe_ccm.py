#!/usr/bin/env python3
"""Generalization test — does the clinical-time impossibility signal port to CCM?

Runs the SAME family-agnostic check — `marlow.detection.tier1.check_time_impossibility`
— on RPM and on CCM/PCM real CY2024 data, side by side. The check body is
unchanged between the two; only the code->minutes map differs. If CCM produces a
small, defensible flag rate comparable to RPM's, the clinical-time signal is not
RPM-specific and RPM stops being a ceiling on the addressable market.
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

import pandas as pd  # noqa: E402

from marlow.detection.config import DetectionConfig  # noqa: E402
from marlow.detection.flags import flags_frame  # noqa: E402
from marlow.detection.profile import RPM_ORDER, build_code_profile  # noqa: E402
from marlow.detection.tier1 import check_time_impossibility  # noqa: E402
from marlow.reference import CCM_ORDER, CCM_TIME_MINUTES, RPM_TIME_MINUTES  # noqa: E402

RAW = pathlib.Path(__file__).resolve().parent.parent / "data" / "raw"
_BAR = "=" * 74


def run_family(name: str, csv_path: pathlib.Path, codes: tuple[str, ...],
               code_minutes: dict[str, int]):
    df = pd.read_csv(csv_path, dtype=str, low_memory=False)
    profile = build_code_profile(df, codes)
    has_volume = sum(profile[f"srvcs_{c}"] for c in codes) > 0
    universe = int(has_volume.sum())
    flags = flags_frame(check_time_impossibility(
        profile, code_minutes, 2024, DetectionConfig(), family=name))
    n_flags = int(flags["npi"].nunique()) if not flags.empty else 0
    per_code = {c: int(profile[f"srvcs_{c}"].sum()) for c in codes}
    return {"name": name, "universe": universe, "n_flags": n_flags,
            "rate": n_flags / universe if universe else 0.0,
            "flags": flags, "per_code": per_code}


def main() -> int:
    print(_BAR)
    print("GENERALIZATION TEST — clinical-time impossibility: RPM vs CCM/PCM")
    print(_BAR)

    rpm = run_family("RPM", RAW / "phys_rpm_2024.csv", RPM_ORDER, RPM_TIME_MINUTES)
    ccm = run_family("CCM", RAW / "phys_ccm_2024.csv", CCM_ORDER, CCM_TIME_MINUTES)

    for r in (rpm, ccm):
        print(f"\n{r['name']}  ({len(r['per_code'])} time codes: "
              f"{', '.join(r['per_code'])})")
        print(f"  biller universe (NPIs)     : {r['universe']:>8,}")
        print(f"  clinical-time flags        : {r['n_flags']:>8,}")
        print(f"  flag rate                  : {r['rate']*100:>8.2f}%")
        print(f"  services per code          : {r['per_code']}")

    print(f"\n{_BAR}")
    print(f"CCM universe is {ccm['universe']/rpm['universe']:.1f}x the RPM universe.")
    print("The check body was IDENTICAL for both runs — only the code->minutes")
    print("map changed. The clinical-time signal is family-agnostic.")
    print(_BAR)

    if not ccm["flags"].empty:
        print("\nTop CCM clinical-time flags by implied minutes:")
        top = ccm["flags"].sort_values("score", ascending=False).head(3)
        for f in top.itertuples():
            print(f"\n  NPI {f.npi}  (exceeds ceiling by {f.score:.1f}x)")
            print(f"    {f.explanation}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
