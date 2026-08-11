# FINDINGS — National throughput

**Date:** 2026-05-21 · **Data:** real CMS CY2024, all states (Physician & Other
Practitioners RPM + CCM; Revalidation Reassignment List). · `python scripts/run_throughput.py`

No detection logic, threshold, or guard was changed for this measurement.

## Headline

At current precision-first thresholds, across all states:

> **~1 escalated fraud network nationally per year**, with ~4 two-provider
> partial networks and ~7 individual impossibility-flagged providers behind it.

This is **single-case scale — below "boutique."** It is emphatically *not*
platform-scale. That is the plain finding, and it changes the business (below).

## The funnel

| Stage | Count |
|---|---|
| RPM + CCM time-code billers screened | 24,558 |
| Tier 1 impossibility-flagged NPIs | **16** (RPM 7, CCM 10; 14 clinical-time, 2 device-supply) |
| Escalated Group PAC IDs (Guard B + Guard A pass) | 3 |
| → **distinct escalated networks** | **1** |
| Two-flagged partial networks (one short of Guard B's N=3) | 4 |
| Individual flagged providers, not networked | 7 |
| Held by Guard A as likely-legitimate MSO | 0 |

## Why "3 clusters" is really "1 network"

The pipeline escalated 3 Group PAC IDs — `[ORG-A]`, `[ORG-B]`, `[ORG-C]`. **They are the same network.**
All three contain the identical trio of flagged providers (NPIs [PROVIDER-A],
[PROVIDER-B], [PROVIDER-C]). Those providers reassign Medicare billing to **90+
Group PAC IDs each** ([PROVIDER-A]: 95; [PROVIDER-B]: 94), so one network surfaces
as many escalated Group PAC IDs.

Throughput must therefore be counted as **distinct networks** (deduped by
flagged-member set), not Group PAC IDs — and exposure summed once per network.
The raw "3 clusters / $184M" is a 3× over-count of one network / $61.3M.
*This is a Layer 3 measurement refinement to make — reported here, not adjusted:
the cluster unit should be the connected component of co-flagged providers, not
the Group PAC ID.* The 54 "clusters with a flagged member" and 51 "leads" counts
are inflated the same way.

## Second-state confirmation (Task 1)

There is **no independent second cluster to confirm [ORG-A] against** —
the national run produced exactly one escalated network. [ORG-A] *is*
that network ([ORG-B] and [ORG-C] are the same trio). It is not a statistical
fluke — p = 1.1e-06, lead member at 15.5× the ceiling — but it stands alone.

The 16 flagged NPIs span 10 states (TX 3, NY 2, FL 2, CT 2, SC 2, MO 1, CO 1,
NJ 1, CA 1, OH 1). The escalated network's trio sits in **CT + MO**. The two
largest Medicare states — **TX (3 flagged) and FL (2 flagged) — produced zero
escalated networks**: their flagged providers do not co-cluster. State-scoping
the slice would only fragment the one national network across CT and MO; the
slice is national by design (SPEC §10), and the national run is the correct unit.

## Strength

The one escalated network is **[ORG-A]-grade**: lead member 15.5× the
8-FTE clinical-time ceiling (248,607 implied hours). Strength distribution of
escalated networks: ≥10× — **1**; 5–10× — 0; 2–5× — 0; <2× — 0. There are no
marginal escalations; the single escalation is the extreme one.

## Guard A at national scale

Guard A caught **0** clusters as likely-legitimate MSOs. With only 16 flagged
NPIs nationally, no billing organisation accumulates ≥3 of them by chance, so
Guard A's Poisson-excess test has nothing to suppress yet. Its logic is proven
by unit test (`test_network.py`); it will bite once the flagged set is large
enough — i.e. once more verticals or lower thresholds enlarge the funnel. At
*today's* scale Guard A is dormant, correctly.

## Exposure

Estimated Medicare allowed across the one escalated network: **~$61.3M** (CY2024
RPM + CCM billing of the three providers). A triage estimate from public
aggregate allowed amounts — **not an audited overpayment** (SPEC §3).

## Data-quality caveats (what makes the national number softer)

1. **Reassignment promiscuity** — flagged providers reassign to up to 95 billing
   groups; "cluster = Group PAC ID" over-counts ~3× until deduped to networks.
2. **CMS ≤10-beneficiary suppression** — small-volume impossible billers are
   absent from the file entirely; the funnel is a floor, not a census.
3. **Precision-first ceiling** — the 8-FTE clinical-time bar catches only the
   extreme by design. The small count is the *defensible floor* of detectable
   network fraud, not the ceiling. The 13 non-escalated flagged providers are
   still real individual impossibility findings.
4. **Two verticals only** — RPM + CCM. The clinical-time check generalises to
   any calendar-month time-based family (`FINDINGS_CCM.md`); each added family
   adds to the funnel.

## Boutique or platform — the business read

**Single-case scale at current scope.** The Layer 3 *network* product escalates
~1 network per year from RPM + CCM at defensible thresholds — that is one large,
well-documented FCA case (~$61M), not a volume funnel. For a qui tam relator
firm one such case a year has real value (relator shares run to millions), but
the engagement model it supports is **boutique / case-by-case, not a SaaS
platform**.

What would move it toward boutique-scale (dozens): (a) more time-based code
families — the clinical-time check already generalises; (b) the node-level
funnel (~16 impossibility flags/year) as a distinct, lower-priced product. What
would move it to platform-scale would require loosening the precision-first
thresholds — which trades away the defensibility that is the whole product.
A small honest number is the finding: **the network moat is real but narrow.**
