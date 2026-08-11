# The Four Data Assumptions — Settlement

Status of `SPEC.md` §8, settled empirically against **real CMS data** on
**2026-05-21**. Data pulled via `scripts/pull_rpm_data.py` (data-api, RPM-filtered);
inspected via `scripts/inspect_assumptions.py`.

Vintages used: Physician & Other Practitioners **CY2024 (D24)** and **CY2023
(D23)** — CMS re-released all assets on 2026-05-21, so CY2024 is now available,
one vintage fresher than the spec assumed. DMEPOS by-Referring-Provider and
by-Supplier files, dy23.

| # | Assumption | Verdict | One-line finding |
|---|-----------|---------|------------------|
| 1 | DMEPOS preserves the referrer→supplier pairing | **FAIL** | No `Suplr_NPI`; the edge is not in the public PUF. |
| 2 | RPM granularity in Physician & Other Practitioners | **PASS** | All 4 RPM codes are own rows; `Tot_Benes` present. |
| 3 | Cross-vintage NPI linkage is stable | **QUALIFIED** | NPI identity is stable; RPM *participation* churns ~25%/yr. |
| 4 | Impossibility checks fire cleanly | **PASS** (after correction #1) | Inversion was broken — demoted to Tier 2; the 3 sound Tier 1 checks flag 66/7,432. |

---

## Assumption 1 — FAIL (the load-bearing one)

The public DMEPOS **"by Referring Provider and Service"** PUF carries `Rfrg_NPI`
and `Tot_Suplrs` (a *count* of distinct suppliers per referrer) — but **no
`Suplr_NPI`**. The companion **"by Supplier and Service"** file is keyed by
`Suplr_NPI` + HCPCS with no referrer column. The two files are independent
aggregates; individual referrer→supplier edges **cannot be reconstructed** from
them.

**Consequence:** the observed `REFERS_TO` edge (Layer 3 spine, `SPEC.md` §7)
cannot be built from public data. Layer 3 must be redesigned around the
connective edges — `SHARES_ADDRESS` (NPPES) and `SHARES_SPONSOR` (Open
Payments) — exactly the fallback the spec anticipated (§8, Assumption 1). The
`Tot_Suplrs` count is still useful as a *node attribute* (referrer fan-out).

## Assumption 2 — PASS

All four RPM codes appear as their own per-NPI rows in the CY2024 file
(`99453`: 3,264 · `99454`: 6,459 · `99457`: 7,037 · `99458`: 4,551 rows). Both
`Tot_Srvcs` and `Tot_Benes` are present. Layer 2 is fully supported on this
file. Note: CMS suppresses rows with ≤10 beneficiaries, so the file is already
pre-filtered to volume ≥11 — small-number suppression is partly done upstream.

## Assumption 3 — QUALIFIED

Of 6,530 NPIs billing RPM in CY2023, 74.4% also billed RPM in CY2024; provider
type is consistent on 99.1% of the overlap. The 99.1% says **NPI identity is a
sound join key**. The 74.4% is *not* NPI instability — it is RPM **service-line
churn** (a quarter of RPM billers start/stop year to year; the population grew
6,530→7,432). This was measured on RPM-filtered data; true population-wide NPI
persistence needs the full files and will be higher.

**Consequence for the trend signal:** a provider "appearing" in RPM is common,
not rare — so `trend_onset` must keep its *at-scale* qualifier to stay precise.

## Assumption 4 — MIXED, and one real correction

Running the four Tier 1 checks across the real CY2024 vintage (7,432 NPIs):

| Check | NPIs flagged | Verdict |
|-------|-------------|---------|
| `clinical_time_impossibility` | 5 (0.1%) | **Clean** — small, defensible. The spec's "most powerful check" works. |
| `device_supply_ceiling` | 16 (0.2%) | **Clean count, but mis-tuned** — 14 of 16 were the 99453 sub-check (re-tuned below). |
| `setup_monitoring_ratio` | 48 (0.6%) | **Clean** — small, defensible. |
| `addon_inversion` | **2,063 (27.8%)** | **BROKEN** — see below. |

**The add-on inversion check is conceptually wrong.** The spec's premise —
"99458 volume exceeding 99457 volume is structurally impossible" — does not
hold. 99458 is billable in *unlimited* increments per patient-month; each 99457
(one per patient-month) can carry 0, 1, 2, 3… 99458 add-ons. Aggregate 99458 >
99457 merely means the average monitored patient-month ran past 40 minutes.

Evidence from CY2024 (2,089 "inverted" NPIs):
- **0 true orphans** (99458 with zero 99457) — CMS claims editing already
  prevents the only genuine impossibility in this family.
- Inversion ratios cluster low: median **1.56**, p90 **2.15**, **max 3.0** —
  not one provider exceeds 3×. This is normal intensive monitoring.

**Recommendation:** demote add-on inversion from Tier 1. The orphan case
(99458 > 0, 99457 = 0) remains a *correct* Tier 1 check — it simply never fires
on public aggregates. The 99458/99457 *ratio* belongs in Tier 2 as a
cohort-relative outlier (a provider at 3.0 vs. a cohort median of 1.56 is
notable, not impossible). This ripples into the synthetic harness and `SPEC.md` §6.

**Applied 2026-05-21 (correction #1).** `tier1.check_addon_orphan` replaces the
inversion check; `tier2.addon_ratio_outliers` is the new cohort-relative
dimension; the coherence guard, synthetic harness and `SPEC.md` §6 are updated.
Re-run on real CY2024 data, the Tier 1 checks now flag **66 of 7,432 NPIs**
(clinical_time 5, device_supply 16, setup_monitoring 48) — small and defensible.
**Caveat:** on public aggregated data the demoted 99458/99457 ratio has a
compressed range (median 1.56, max 3.0) and so carries only a weak Tier 2
signal; the orphan Tier 1 check is correct but dormant. The whole 99458-vs-99457
family — the spec's original "simplest + most striking check" — turns out to
carry little fraud signal in public data. The genuine Tier 1 workhorses are
clinical-time, device-supply, and setup/monitoring.

**Device-supply re-tune (2026-05-21).** The `device_supply_ceiling` check
covered three codes; re-examined against real CY2024 data:

- **99454** (once per 30 days) and **99457** (once per calendar month) have
  genuine calendar ceilings of ~13 services/beneficiary/year — real arithmetic
  impossibilities. Above 13: 99454 = 2 NPIs, 99457 = 0. **Kept as Tier 1**, and
  a calendar bound is *more* defensible than any distribution percentile.
- **99453** has **no** calendar ceiling — it is once *per device*, and a
  patient's device count is not bounded by the calendar. Its real CY2024
  per-beneficiary distribution is a degenerate point-mass at exactly 1.0
  (median 1.0, **MAD = 0**) — robust statistics cannot be derived. **Demoted to
  a Tier 2 lead** (`setup_rate`) with an absolute threshold of 3.0
  setups/beneficiary (empirical p99.5 ≈ 3; above it implies most patients had
  3+ devices). On real CY2024 it flags 11 NPIs — re-billed setups (churn), a
  lead, not an impossibility.

**setup/monitoring demotion (2026-05-21).** Building the end-to-end slice
(FINDINGS_SLICE.md) surfaced a third mis-classified check. The
`setup_monitoring_ratio` phantom direction flagged on `benes_99453` ≈ 0 — but
**41 of 42** phantom flags fire on `benes_99453` exactly 0, and CMS suppresses
≤10-beneficiary rows, so "0 setups" really means "0–10 setups." Billing
organisations also split setup vs. monitoring billing across NPIs. It is not an
arithmetic impossibility — **demoted to a Tier 2 lead.** The Tier 1 layer is now
three checks, every one a genuine clock- or calendar-bounded impossibility:
addon_orphan, clinical_time_impossibility, device_supply_ceiling.

**clinical-time uniform ceiling (2026-05-21).** The clinical-time check had an
individual/org ceiling split (1 vs 8 assumed FTE). Run with real entity types it
flagged 297 NPIs — but an "individual" NPI legitimately directs clinical staff
(CCM/RPM time codes *are* clinical-staff time), so a 1-FTE individual bar
produces arguable flags. Replaced with **one uniform generous ceiling** (8 FTE =
960,000 min): a flag now means "exceeds even an 8-FTE clinical team — impossible
regardless of staffing." 16 flags on real CY2024 RPM+CCM, all unarguable.

Net Tier 1 on real CY2024 after all corrections: a small, fully defensible set —
every flag a genuine clock- or calendar-based arithmetic impossibility.

**Generalization (2026-05-21, see FINDINGS_CCM.md).** The clinical-time check
was ported to Chronic Care Management / Principal Care Management with no logic
change — CCM universe 21,047 NPIs (2.8× RPM). The signal is family-agnostic;
RPM is the first validated vertical, not a ceiling on the addressable market.

---

## Net

The assumption-checking discipline did its job: it caught a broken "crown
jewel" Tier 1 check **before** it generated ~2,000 defamatory false
"impossibility" flags, confirmed the other three Tier 1 checks survive real
data, and established that Layer 3's edge must be redesigned. Settle these
(demote inversion; redesign Layer 3 around connective edges) before modelling
real data further.
