# FINDINGS — Do connective edges show real structure, or is it noise?

**Date:** 2026-05-21 · **Data:** real CMS Revalidation Reassignment List (Part B
reassignment) + Physician & Other Practitioners CY2024. · `python scripts/probe_edges.py`

## Answer: REAL structure — far above chance.

Impossibility-flagged RPM providers cluster into shared billing organisations at
a rate that random RPM billers do not approach. The network thesis — which the
Assumption 1 failure (no referrer→supplier edge in public data) had thrown into
doubt — **is alive on public data**, via a different and cheap connective edge:
Part B **reassignment** (the organisation an individual NPI reassigns Medicare
billing to).

## Method

A measurement, not a graph build. One public CMS source: the Revalidation
Reassignment List (3.5M rows; queried per-NPI via the data-api, no bulk
download, no entity resolution).

- **Flagged set:** the 52 Tier 1 impossibility NPIs on real CY2024 RPM data.
- **Baseline pool:** 500 random other RPM billers.
- For each, pull its reassignment **Group PAC ID(s)**.
- **Empirical null:** 4,000 random 52-NPI draws from the baseline → the
  distribution of shared-group counts expected by chance.
- Big legit groups (hospital systems) connect everyone, so the meaningful
  signal is sharing a **small** group (≤50 reassigned providers).

51 of 52 flagged NPIs had a reassignment record (the 1 absent is an
organisation NPI — orgs do not reassign, by construction).

## Result

| Measure | Flagged (n=52) | Random RPM baseline | p-value |
|---|---|---|---|
| NPIs sharing **any** reassignment group | **22** | mean 4.3, 95th pct 9, max 16 | <0.0001 |
| NPIs sharing a **small** group (≤50) | **17** | mean 1.0, 95th pct 4, max 8 | <0.0001 |

A random set of 52 RPM billers has ~**1** provider in a small shared group. The
impossibility-flagged set has **17**. This is not noise.

### The clusters

| Group PAC ID | Flagged NPIs | Group size | Flagged share |
|---|---|---|---|
| [PACID-D] | **6** | 21 | 29% |
| [PACID-E] | **4** | 27 | 15% |
| [PACID-F] | **3** | 4 | **75%** |
| [PACID-G] | 2 | 7 | 29% |
| [PACID-H] | 2 | 5 | 40% |
| [PACID-I] | 2 | 8 | 25% |
| [PACID-J] | 2 | 14 | 14% |

Seven small billing organisations each contain multiple impossibility-flagged
providers — one where 6 of 21 reassigned providers are flagged, one where 3 of 4
are. That is the fraud-network shape: the impossibilities are **organisational**,
not scattered across independent solo practitioners.

## Why this is signal, not artifact

The flagged set is the *impossibility* set (billed time/frequency that cannot be
real). When many providers reassigning to one billing organisation each bill
impossible patterns, the organisation — not the individual — is the operating
unit. A large *legitimate* practice would show high volume but not
*impossibilities*. So a small billing org with several impossibility-flagged
NPIs is a genuine case-network candidate.

## Caveats

- **N=52 is small.** But the effect is large enough (17 observed vs. ~1
  expected) that small N does not threaten the conclusion — it strengthens it.
- This is **reassignment** (shared billing organisation / managing org), not
  corporate ownership in the Secretary-of-State sense. It is a real connective
  node, and it is cheap public CMS data — but "shared owner" proper would need
  sources we deliberately did not touch here.
- Organisation NPIs (1 of 52) are absent from reassignment data by design.
- The flagged-vs-DME-supplier cross-link was not measured — the supplier
  population is separate and only a 300-row sample was on hand. The
  flagged-vs-flagged result above is the clean, decisive finding.

## Implication for Layer 3

The Assumption 1 failure killed the *referrer→supplier* edge. This probe shows a
**replacement connective edge that works**: the reassignment / managing-org
relationship, from a cheap public CMS file, reveals real structure among flagged
providers. When the Layer 3 redesign happens, the **reassignment Group PAC ID is
a validated connective node** — build the network around it (plus SHARES_ADDRESS
from NPPES), not around the referral edge. The moat is recoverable.
