#!/usr/bin/env python3
"""Marlow Layer 2 demo — synthetic data -> detection -> one dossier.

Runs the full Layer 2 pipeline over the synthetic harness, shows that every
planted fraud pattern is caught (and that the legit-high-utilizer trap is NOT
escalated), and prints one case as a dossier-style writeup.
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from marlow.detection import detect  # noqa: E402
from marlow.network import build_clusters, escalate_clusters  # noqa: E402
from marlow.synthetic import generate_dataset  # noqa: E402

_BAR = "=" * 74


def main() -> int:
    ds = generate_dataset()
    world = ds.v2023
    result = detect(world, prior_world=ds.v2022)

    print(_BAR)
    print("MARLOW — DME/RPM fraud-network detection  |  Layer 2 + 3 demo (synthetic)")
    print(_BAR)
    print(f"Vintage {world.vintage}: {len(result.profile):,} NPIs screened "
          f"(prior vintage {ds.v2022.vintage} supplied for trend analysis).")
    print(f"  Tier 1 impossibility flags : {len(result.tier1):>4}")
    print(f"  Tier 2 outlier flags       : {len(result.tier2):>4}")
    print(f"  Hard flags                 : {len(result.hard):>4}")
    counts = result.verdicts["status"].value_counts()
    print(f"  Verdicts -> case_candidate: {counts.get('case_candidate', 0)}, "
          f"lead: {counts.get('lead', 0)}")

    # ----- Layer 3: reassignment clusters ---------------------------------
    flagged = set(result.tier1["npi"])
    base_rate = len(flagged) / max(len(result.profile), 1)
    assessments = escalate_clusters(
        build_clusters(world.reassignment, flagged), base_rate)
    escalated_groups = {a.cluster.group_pac_id for a in assessments
                        if a.status == "case_candidate"}

    # ----- planted-case regression view -----------------------------------
    print(f"\n{_BAR}\nPLANTED-CASE CHECK (the synthetic harness as regression suite)\n{_BAR}")
    t1_by = _by_npi(result.tier1)
    t2_by = _by_npi(result.tier2)
    hard_npis = set(result.hard["npi"])
    verdict_by = {r.npi: r for r in result.verdicts.itertuples()}

    ok = True
    for case in world.planted:
        if case.layer == "graph":
            print(f"  [ -- ]  {case.pattern:<26} legacy referral-edge plant (superseded)")
            continue
        if case.layer == "network":
            hit = case.npi in escalated_groups
            good = hit == case.should_escalate
            ok &= good
            print(f"  [{'PASS' if good else 'FAIL'}]  {case.pattern:<26} "
                  f"{'cluster escalated -> case candidate' if hit else 'not escalated'}")
            continue
        detected, note = _evaluate(case, t1_by, t2_by, hard_npis, verdict_by)
        ok &= detected
        print(f"  [{'PASS' if detected else 'FAIL'}]  {case.pattern:<26} {note}")
    print(f"\n  {'All planted patterns detected as expected.' if ok else 'MISMATCH — see FAIL rows above.'}")

    # ----- Layer 3 cluster verdicts ---------------------------------------
    print(f"\n{_BAR}\nLAYER 3 — REASSIGNMENT CLUSTERS ({len(assessments)})\n{_BAR}")
    for a in assessments:
        print(f"  [{a.status}]  Group PAC ID {a.cluster.group_pac_id}  "
              f"({a.cluster.flagged_count} flagged / {a.cluster.group_size} in group)")
        for line in _wrap(a.basis):
            print(f"      {line}")

    # ----- case-candidate table -------------------------------------------
    cand = result.case_candidates().sort_values("estimated_rpm_allowed", ascending=False)
    print(f"\n{_BAR}\nCASE CANDIDATES ({len(cand)})  — leads requiring human review, not verdicts\n{_BAR}")
    for r in cand.itertuples():
        print(f"  NPI {r.npi}  ${r.estimated_rpm_allowed:>14,.0f}  {r.status}")
        print(f"      basis: {r.basis}")

    # ----- one dossier ----------------------------------------------------
    _print_dossier(result, world)
    print("\nDisclaimer: every output above is a CANDIDATE FOR REVIEW derived from")
    print("aggregated public data — never proof of a false claim. (spec §3, §12)")
    return 0 if ok else 1


def _by_npi(flags) -> dict[str, set[str]]:
    if flags.empty:
        return {}
    return flags.groupby("npi")["check"].apply(lambda s: set(s)).to_dict()


def _evaluate(case, t1_by, t2_by, hard_npis, verdict_by) -> tuple[bool, str]:
    """Did detection catch a planted case exactly as its label requires?"""
    if case.layer == "hard_flag":
        hit = case.npi in hard_npis
        return hit, ("flagged as ineligible referrer" if hit else "NOT flagged")

    got_t1 = t1_by.get(case.npi, set())
    got_t2 = t2_by.get(case.npi, set())
    missing_t1 = set(case.expected_tier1) - got_t1
    missing_t2 = set(case.expected_tier2) - got_t2
    v = verdict_by.get(case.npi)
    escalated = bool(v) and v.status == "case_candidate"

    if missing_t1 or missing_t2:
        return False, f"missing checks: {sorted(missing_t1 | missing_t2)}"
    if escalated != case.should_escalate:
        want = "escalate" if case.should_escalate else "NOT escalate"
        return False, f"expected to {want}, got status '{v.status if v else 'none'}'"
    detail = ", ".join(sorted(got_t1 | got_t2)) or "no flags"
    tail = "-> case candidate" if case.should_escalate else "-> held as lead"
    return True, f"{detail} {tail}"


def _print_dossier(result, world) -> None:
    """A dossier-style writeup for the highest-exposure case candidate."""
    cand = result.case_candidates()
    in_profile = cand[cand["npi"].isin(set(result.profile["npi"]))]
    if in_profile.empty:
        return
    row = in_profile.sort_values("estimated_rpm_allowed", ascending=False).iloc[0]
    npi = row["npi"]
    planted = world.find_planted(npi)
    tax = world.nppes.loc[world.nppes["NPI"] == npi, "taxonomy"]

    print(f"\n{_BAR}\nDOSSIER — NPI {npi}  (highest-exposure case candidate)\n{_BAR}")
    print(f"  Specialty (NPPES taxonomy) : {tax.iloc[0] if len(tax) else 'unknown'}")
    print(f"  Estimated RPM allowed      : ${row['estimated_rpm_allowed']:,.0f}")
    print(f"  Verdict                    : {row['status']}")
    print(f"  Basis                      : {row['basis']}")
    if planted:
        print(f"  (synthetic ground truth    : planted '{planted.pattern}')")
    print("\n  Evidence — every flag decomposed into human-readable findings:")
    flags = result.all_flags()
    for i, f in enumerate(flags[flags["npi"] == npi].itertuples(), start=1):
        print(f"\n   {i}. [{f.tier}/{f.check}]")
        for line in _wrap(f.explanation):
            print(f"      {line}")


def _wrap(text: str, width: int = 66) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
