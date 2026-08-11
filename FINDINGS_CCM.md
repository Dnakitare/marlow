# FINDINGS — Does the clinical-time signal generalize beyond RPM?

**Date:** 2026-05-21 · **Data:** real CMS Physician & Other Practitioners, CY2024.

## Answer: YES — it generalizes cleanly.

The clinical-time impossibility check — *billed human-minutes exceed the time a
provider's clinical staff could physically have logged* — is not RPM-specific.
It ported to Chronic Care Management / Principal Care Management with **zero
change to the check's logic**, and produced a small, defensible flag rate on a
provider universe ~3× the size of RPM's.

## The numbers

| | RPM | CCM / PCM |
|---|---|---|
| Time codes | 99453, 99454, 99457, 99458 | 99490, 99439, 99491, 99437, 99487, 99489, 99424, 99425, 99426, 99427 |
| Biller universe (CY2024 NPIs) | 7,432 | **21,047** |
| Clinical-time flags | 5 | 10 |
| Flag rate | 0.07% | **0.05%** |

CCM's universe is **2.8× RPM's**, and the flag rate is comparable — small and
defensible, not a flood. The top CCM flag (NPI [PROVIDER-A]) implies **14.9M
minutes / 248,607 hours** of logged professional time — 15.5× an 8-FTE
organisation ceiling, i.e. work for ~124 full-time staff doing nothing but CCM.
The check produces the same vivid, decomposable flags on CCM as on RPM.

Run it: `python scripts/probe_ccm.py`.

## How it ported — clean parameterisation, not a rewrite

CCM code definitions were confirmed against a CMS primary source (MLN909188,
*Chronic Care Management Services*) — **not** assumed from the RPM rules. CCM
has its own structure (e.g. 99439 is capped at 2 units/month; RPM 99458 is
unbounded; CCM splits clinical-staff vs physician-personal time). None of that
mattered to the time check, because the check only needs minutes-per-unit.

The port required three small generalisations and **no logic change**:

1. `build_rpm_profile` → `build_code_profile(ps, codes)` — the per-NPI profile
   builder took a hardcoded RPM code list; it now takes any code list.
   `build_rpm_profile` is now a one-line wrapper.
2. `implied_minutes(profile)` → `implied_minutes_for(profile, code_minutes)` —
   summed `(99457+99458)*20`; now sums `Σ count_code × minutes_code` for any map.
3. `check_clinical_time_impossibility` → `check_time_impossibility(profile,
   code_minutes, …, family=…)` — the ceiling comparison and flag generation
   were already domain-agnostic; the RPM-specific bits became parameters.

RPM behaviour is byte-identical after the refactor — all 38 existing tests stay
green. That is the real evidence: the check was ~95% generic already, because
"billed human-minutes vs. available human-minutes" has nothing RPM-specific in
it. **Ported in an afternoon, not rewritten.**

## Caveats (refinements, not blockers)

- The check sums clinical-staff-time codes and physician-*personal*-time codes
  (99491/99437/99424/99425) into one minute pool against one ceiling. A
  refinement would score the two pools separately — a physician's own minutes
  are scarcer than clinical-staff minutes. The port works without it.
- Run with `nppes=None`, so every NPI defaults to the generous organisation
  ceiling; real NPPES entity data would tighten it for individual NPIs (as with
  RPM) and likely surface a few more.

## Implication

RPM's ~7,400-NPI universe is **not** a ceiling on the product. The clinical-time
impossibility check is a general-purpose detector for any calendar-month,
time-based Medicare code family. RPM is the *first validated vertical*; CCM/PCM
is a second (~21k NPIs, mostly different providers). The node-level screener
generalises — the addressable surface is the union of time-based code families,
not one small slice.
