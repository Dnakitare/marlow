# FINDINGS — Multi-year backtest (CY2022–CY2024)

**Date:** 2026-05-21 · **Data:** real CMS Physician & Other Practitioners
(RPM + CCM) CY2022, CY2023, CY2024; Revalidation Reassignment List. ·
`python scripts/run_backtest.py`

The identical national pipeline that produced the CY2024 result — Tier 1
impossibility checks → reassignment clusters → Guard A/B escalation →
connected-component dedup into distinct networks — run on three years. No
detection logic, threshold, guard, ceiling, or cluster definition was changed.

## The question

Is the escalated-network yield **renewable** (~1 fresh network per year, a thin
but real recurring source) or **one-and-done** (we found the single worst
operation and the well is dry)?

## Three years, side by side

| | CY2022 | CY2023 | CY2024 |
|---|---|---|---|
| Time-code billers screened | 17,224 | 21,069 | 24,558 |
| Tier 1 impossibility-flagged NPIs | 5 | 9 | 16 |
| — flag rate | 0.029% | 0.043% | 0.065% |
| — clinical-time / device-supply | 4 / 1 | 7 / 2 | 14 / 2 |
| **Escalated networks** (connected-component) | **0** | **0** | **1** |
| Two-flagged partial networks | 0 | 0 | 4 |
| Individual flagged, not networked | 5 | 9 | 5 |
| Guard A suppressions | 0 | 0 | 0 |
| Escalated-network exposure | $0 | $0 | ~$61.3M |

(The CY2024 row reproduces `FINDINGS_THROUGHPUT.md` exactly — the pipeline is
consistent.)

## Renewability verdict: not renewable — one-and-done so far

The three-year escalated-network count is **0, 0, 1**. Cross-referenced by NPI,
**every NPI that has ever been in an escalated network is from the single CY2024
network** — there is no escalated network in CY2022 or CY2023 at all.

This fits none of the three labels cleanly, because there is only **one**
network in three years of data:
- **Not (a) renewable** — there is no ~1-fresh-network-per-year stream; two of
  the three years produced zero.
- **Not (b) persistent** — the network did not exist in CY2022/CY2023; it
  *formed* in CY2024.
- **Not (c) mixed** — "mixed" needs multiple networks; there is one.

The honest functional answer: **the method has found one escalated network, in
the most recent year, and nothing behind it.** As a recurring lead source it is
**unproven** — the backward-looking yield is one network per three years
(~0.3/year), not one per year.

**One genuine counter-signal — the input funnel is growing.** Tier 1-flagged
providers went 5 → 9 → 16 and the flag *rate* doubled (0.029% → 0.065%) as RPM/CCM
adoption grew. CY2024 also produced 4 two-flagged partial networks (one short of
escalation) where CY2022/2023 produced none. So the forward picture is "small but
growing," not "static." Escalation is gated by needing **≥3 impossibility-flagged
providers to co-cluster** — rare on a 5–16-provider base; as the base grows that
becomes less rare. The backtest does not *confirm* renewability, but it does not
rule out that CY2025+ produces more.

## [ORG-A]: the lead provider IS a multi-year persistent pattern

This matters for the existing lead regardless of the renewability answer.

| Trio member | CY2022 | CY2023 | CY2024 |
|---|---|---|---|
| **[PROVIDER-A]** (the lead) | **3.3×** | **16.7×** | **15.5×** |
| [PROVIDER-B] | not flagged | not flagged | 2.4× |
| [PROVIDER-C] | not flagged | not flagged | 1.2× |

The lead provider, NPI **[PROVIDER-A]**, has billed arithmetically impossible
clinical time in **all three consecutive years** — ramping from 3.3× the
clinical-time ceiling in CY2022 to 16.7× in CY2023 (worse than CY2024's 15.5×).
A three-year, escalating, impossible-billing pattern is **materially stronger
evidence than the single-year flag** — it should be stated explicitly in any
outreach: this is not a one-year anomaly.

But the **network** (the 3-provider cluster) is a **CY2024 formation**: the other
two members only crossed the impossibility bar in CY2024, and at marginal
multiples (2.4× and 1.2×). So the picture is one *persistent impossible provider*
that *became a cluster* in CY2024 when two more impossible billers entered its
shared billing organisations. The network's escalation rests on one rock-solid
member plus two marginal, new ones.

## Cross-year caveats (what makes the comparison softer than it looks)

- **Reassignment is a current snapshot.** CMS publishes no historical
  reassignment list, so CY2022/CY2023 flagged providers were clustered using
  *today's* billing-org relationships — a 3–4-year gap. This could mis-cluster
  earlier years. It is largely moot here: CY2022/2023 had only 5/9 flagged
  providers and *zero* even reached a two-flagged pair, so no clustering choice
  would have produced an escalation.
- **PCM codes (99424–99427) were introduced January 2022.** CY2022 is their
  first year — volumes were ramping — which slightly depresses the CY2022 CCM
  flag count relative to later years.
- **The growing universe (17k → 25k) is real adoption growth**, not a coverage
  artifact — RPM/CCM billing genuinely expanded. The doubling flag *rate* is
  therefore a real intensification, not a denominator effect.
- CMS ≤10-beneficiary row suppression is consistent across all three vintages.

## What it means

The backtest **confirms and sharpens** `FINDINGS_THROUGHPUT.md`: the Layer 3
*network* product is single-case scale — three years of national data yield
**one** escalated network. It is **not a demonstrated renewable pipeline.** The
business value of the network engine is "find the one large, well-documented
operation" — and the one it found ([ORG-A]'s lead) is now a *three-year*
pattern, which makes that single case unusually strong. The renewable,
growing signal is the **node-level** funnel — individual impossibility-flagged
providers, 5 → 9 → 16 and rising — but those are providers, not networks.
