# FINDINGS — The minimal end-to-end slice

**Date:** 2026-05-21 · **Data:** real CMS CY2024 (Physician & Other Practitioners
RPM + CCM; Revalidation Reassignment List). · `python scripts/run_slice.py`

## Did the end-to-end path produce a defensible dossier? — Yes.

The thinnest path — Tier 1 impossibility checks → reassignment clusters →
Guard A + Guard B → one dossier — runs end-to-end on real public data and
produces a dossier whose spine is the unimpeachable clinical-time check.

## The numbers

| | |
|---|---|
| Time-code billers screened (RPM + CCM) | 24,558 |
| Tier 1 impossibility-flagged | **16** (RPM 7, CCM 10) — base rate 0.065% |
| Reassignment clusters with ≥1 flagged member | 54 |
| **Escalated to case candidate** | **3** |
| Held below Guard B floor (1–2 flagged members) | 51 |
| Held by Guard A (MSO / base-rate) | 0 |
| Cleared by allowlist | 0 |

The three escalated clusters — each 3 impossibility-flagged members, all flagged
by the **clinical-time** check:

| Group PAC ID | Billing org | Flagged / size | Poisson p |
|---|---|---|---|
| [PACID-A] | [ORG-A] | 3 / 29 | 1.1e-06 |
| [PACID-B] | [ORG-B] | 3 / 49 | 5.3e-06 |
| [PACID-C] | [ORG-C] | 3 / 67 | 1.3e-05 |

## The dossier

`[ORG-A]` (Group PAC ID [PACID-A]) — 29 providers reassign to it,
**3 carry Tier 1 clinical-time impossibility flags**, vs. 0.02 expected at the
population base rate (Poisson **p = 1.1e-06**). The lead member, NPI [PROVIDER-A],
billed CCM time-codes implying **14,916,420 minutes (248,607 hours)** of logged
professional time — **15.5× what an 8-FTE clinical team could log in a year** —
impossible regardless of staffing. Verified directly against the public file:
372,284 units of 99490 + 373,475 of 99439. Combined estimated exposure across
the 3 flagged members: ~$61.3M.

The dossier's spine is the per-provider impossibility math; the cluster
corroborates. Cluster membership is never itself a finding.

## The gate the slice caught

As first built, the slice's strongest cluster was `[ORG-D]` (6 flagged of
21) — but all 6 were flagged by `setup_monitoring_ratio` (phantom direction),
and on inspection that check is **not FCA-defensible**: 41 of 42 phantom flags
fire on `benes_99453 == 0`, and CMS suppresses ≤10-beneficiary rows, so "0
setups" actually means "0–10 setups." Billing organisations also split setup vs.
monitoring billing across NPIs. Per the hard rule — no pickable-apart check in
the Tier 1 dossier path — `setup_monitoring_ratio` was **demoted to Tier 2**
(the third such demotion, after add-on inversion and the 99453 device ceiling).
With it demoted, cluster escalation is driven only by genuine arithmetic
impossibilities, and the dossier spine became the clinical-time check.

A parallel gate: the clinical-time check's individual/org ceiling split was
replaced with **one uniform generous ceiling** (8 FTE). An "individual" NPI can
direct clinical staff, so a 1-FTE individual ceiling produced arguable flags
(297 of them). A single generous bar means every flag reads "exceeds even an
8-FTE team" — unarguable. 16 flags, all unimpeachable.

## Escalation / false-positive ratio

3 escalated of 54 clusters-with-a-flagged-member; 51 held as leads (1–2 flagged
members — below the Guard B convergence floor); 0 escalations. **No Guard A
suppression was needed at this scale** — with 16 rare flags, no MSO accumulated
≥3 by chance. Guard A's MSO-suppression is proven by unit test
(`test_network.py`), not exercised here; it will matter as the flag set grows.
The ratio is healthy: precision-first, a small escalated set, the long tail of
1–2-flag clusters correctly held back.

## Demo-readiness

**Demo-ready for a design-partner firm**, with two honest caveats stated in the
dossier itself:
- The $61M is an order-of-magnitude triage figure from public aggregate allowed
  amounts — not an audited overpayment.
- Of the 3 flagged members, one (NPI [PROVIDER-A]) is overwhelming (15.5×); the
  other two are 2.4× and 1.2× over the ceiling — the 1.2× member is a
  corroborating lead, not an independent spine. The cluster's strength rests on
  the lead member plus the concentration statistic (p = 1.1e-06).

The path holds. Next: pull a second vintage to add temporal onset to the
cluster signal, and seed the Guard A allowlist as clusters are reviewed.
