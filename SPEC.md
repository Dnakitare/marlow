# Project Spec — DME/RPM Medicare Fraud-Network Detection Engine

> **Purpose of this document.** This is a self-contained handoff brief for continuing the project in Claude Code. It carries all context, architecture, constraints, and the immediate next steps decided during the planning phase. A fresh session should be able to read this file and start implementation without re-deriving anything. Read it top to bottom once before writing code.

---

## 1. What we're building (the one-paragraph version)

A B2B SaaS analytics engine that screens **public** Medicare data to surface candidate healthcare-fraud *networks* — specifically in the **DME (durable medical equipment) and RPM (remote patient monitoring)** space — and produces defensible, evidence-backed case dossiers. The engine runs the same core two ways: **offense** (sold to qui tam / False Claims Act plaintiff firms for case selection) and **defense** (sold to health systems and defense counsel to self-audit before a relator finds them). Build the engine once; reframe the output per buyer.

The product's value is **precision, not lead volume.** It must produce a small number of highly defensible flags, each decomposable into human-readable evidence. This is a deliberate response to the enforcement environment (see §3).

---

## 2. Why this wedge (context behind the decision)

We pressure-tested five candidate fraud theories and chose DME/RPM-network detection. Reasoning, kept because it should constrain implementation choices:

- **Medicare Advantage risk-adjustment** is the highest-dollar theory (the Jan 2026 Kaiser settlement was $556M, relators got ~$95M) **but** its evidence lives in encounter data and patient charts, not public files — wrong fit for a public-data screening engine. It's a **phase-two, defense-side** expansion that runs on a customer's own data.
- **Telehealth controlled-substance prescribing** is a strong wedge but its sharpest signal is muddier in public data (legit psychiatry/ADHD practices also prescribe stimulants heavily), and cases skew criminal/DOJ-led (less qui tam upside). This is **slice two**, reusing most of the engine.
- **Algorithmic "digital kickback" / EHR-manipulation** is the novel frontier but essentially undetectable from public data (evidence is in software design). Park it.
- **Traditional FFS upcoding (E/M, modifier -25)** is the most detectable but the most commoditized — every program-integrity vendor does it. It's a feature, not a wedge.
- **DME/RPM** wins on **evidentiary cleanliness**: RPM bills through a tiny rigid set of CPT codes whose fraud patterns are near-arithmetic (see §6), and DME fraud is the textbook *network* crime whose structure is legible in a real public referral dataset (see §5). It lets both the node-level checks and the network layer shine on the same vertical.

**Chosen first vertical slice: DME/RPM.** Telehealth-prescribing is slice two.

---

## 3. Market & regulatory tailwind (why now)

- **DOJ FOCUS initiative (announced April 30, 2026)** — "Fraud Oversight through Careful Use of Statistics." DOJ is explicitly courting "data-miner" whistleblowers who file qui tam complaints based on *publicly available government data* rather than insider knowledge. This reverses the old public-disclosure-bar concern that made pure-public-data screening legally weak. The wedge must stay detectable from public data to ride this.
- **FOCUS came with a caution**: data-miners should be *judicious*, not flood the system with weak filings. This is the regulatory basis for our precision-over-volume discipline.
- FY2025: record 1,297 qui tam suits; FCA recoveries hit $6.8B (highest ever), ~83–84% from healthcare. FY2026 already past 780 qui tam complaints at midpoint.
- Enforcement is now "data-driven and pattern-focused" — practices get flagged because their data doesn't look like their peers'. HHS-OIG has an open audit project on Medicare Part B RPM specifically.

**Hard ethical/legal line for the product (must never be crossed in messaging or output):** Public data is aggregated and de-identified. The engine detects *patterns and structures* — it produces **candidates for review**, never proof that a specific claim was false. Outputs are allegations/leads requiring human (ideally counsel) judgment. Mislabeling a provider as a "fraudster" is defamatory. Every output must be framed accordingly.

---

## 4. Architecture overview (five layers)

```
Layer 1  Ingestion & normalization   — versioned bulk loads, cross-vintage entity linkage
Layer 2  Cohort & outlier engine     — per-NPI node-level flags (Tier 1 impossibility + Tier 2 statistical)
Layer 3  Network graph               — referral graph + structural pattern detection (the moat)
Layer 4  Explainability & scoring     — case-strength scoring mapped to legal theory
Layer 5  Case-dossier output          — the salable artifact
```

`NPI` (National Provider Identifier) is the universal join key across every dataset; it is the spine of the whole system.

### Layer 1 — Ingestion & normalization
- Annual bulk loads (these are **not** streaming sources — data lags ~12–18 months; latest Part D vintage is CY2023).
- **Explicit data-vintage versioning is mandatory**, not optional. Two reasons: (a) billing rules change by year (see RPM 2026 rule change in §6) so checks must be pinned to the vintage they apply to; (b) every dossier must be reproducible against a frozen snapshot — a firm that can't reproduce the basis for a filing won't file on it.
- **Cross-vintage entity resolution** is load-bearing: NPIs change, providers move, individual vs. org NPIs need linking, one human may hold multiple NPIs. Need a stable internal entity ID that survives across yearly vintages so trends are computable. The "sudden subgraph" signal (§7) dies without this.

### Layer 2 — Cohort & outlier engine
The layer everyone underestimates and where false positives are born. Detailed in §6.

### Layer 3 — Network graph (differentiated IP)
Detailed in §7. Wants a real graph database (Neo4j or similar); community detection over millions of NPIs is where a relational-only approach falls down.

### Layer 4 — Explainability & case-strength scoring
No black box. Every flag decomposes into human-readable evidence. Case-strength maps to the specific legal theory (AKS/kickback, medical necessity, false claim) — which is possible *because* the wedge is narrow.

### Layer 5 — Case-dossier output
Per flagged network: the subgraph visual, ranked convergence evidence, supporting public records, dollar exposure, mapped legal theory, correct reporting channel.

### Stack notes
- Cohort/outlier engine: plain Python (pandas/numpy/scikit), annual batch — do **not** over-engineer for streaming we don't have.
- Graph: graph DB (Neo4j/similar) for the traversal + community detection.
- Version data vintages explicitly so every dossier is reproducible against a frozen snapshot.

---

## 5. Data sources (all public, all NPI-keyed)

| # | Dataset | Role | Notes |
|---|---------|------|-------|
| 1 | **Medicare Part D Prescribers — by Provider and Drug** | Prescribing-fraud core (slice two) | Per-NPI per-drug fill counts + cost. Latest vintage CY2023. |
| 2 | **Medicare Physician & Other Practitioners — by Provider and Service** | Utilization/billing core (DME + RPM live here) | Per-NPI per-HCPCS service counts + payments + beneficiary counts. |
| 3 | **Referring Provider DMEPOS PUF — "Detailed Data (By Referring Provider and HCPCS)"** | **The referral edge** | 2021 tech spec showed `RFR_NPI` (referrer) + `SUP_NPI` (supplier) at claims level. **Whether the published PUF preserves the referrer↔supplier pairing is Assumption 1 — verify first.** |
| 4 | **NPPES** (NPI registry, full replacement file) | Enrichment | Taxonomy/specialty, practice address, entity type. Powers cohorts + address nodes + geo. |
| 5 | **Open Payments** | Kickback/AKS signal layer | Industry→provider transfers, NPI-keyed. Enrichment — pull after core holds. |
| 6 | **LEIE** (excluded individuals/entities) + **SAM** debarment | Hard-flag lists | Excluded provider still billing/referring = near-certain hit. |
| 7 | **Order and Referring dataset** | Free hard-flag layer | Lists NPIs *legally eligible* to order/refer. Ineligible NPI appearing as a referrer = near-tautological flag. |

**Data limitations baked in (state these in product, never cross them):** Medicare FFS + Part D only (~two-thirds of beneficiaries; misses commercial and straight Medicaid); aggregated annually with 12–18 month lag; beneficiary-level de-identified. Detect patterns/structures, never individual false claims.

---

## 6. Layer 2 spec — RPM node-level detection

### The RPM CPT codes and billing rules (the foundation — checks are only valid if these hold)

- **99453** — initial device setup + patient education. Billable **once per device per patient** (one-time, not recurring). Cleanest fraud signal because high counts = high *new-patient enrollment*.
- **99454** — device supply, **once per patient per 30 days**; pre-2026 rule requires ≥16 days of transmitted readings.
- **99457** — first 20 minutes of monitoring/management time, **per calendar month**, requires ≥20 min logged + ≥1 real-time interactive communication. Once per patient per month.
- **99458** — each *additional* 20 minutes; **add-on to 99457**; unlimited increments per month.

**2026 rule change (versioning matters):** AMA removed the 16-day requirement from the 99454 descriptor effective Jan 2026 and introduced **99445** (2–15 days of data); 99445 and 99454 cannot be billed together in the same period. **However**, CMS coverage policy still references the 16-day threshold as of early 2026. **We score against CY2023 data now → build checks on the pre-2026 (16-day) model, and version them so the 2026 rule applies only to future vintages.**

**Two bedrock relationships for the impossibility checks:**
1. **99458 can never exist without a 99457** (add-on) — a 99458 with *zero* 99457 is structurally impossible. **Correction (verified against real CY2024 data, 2026-05-21):** 99458 volume merely *exceeding* 99457 is **not** impossible — 99458 is billable in unlimited increments per patient-month, so aggregate 99458 > 99457 is ordinary intensive monitoring. See `ASSUMPTIONS.md` §4.
2. **99457/99458 are time-based** — every unit = 20 minutes of a human professional's logged month. Total implied minutes are capped by real clock time.

### Tier 1 — impossibility checks (near-tautological; each is self-explaining)

Fire per-NPI per-vintage. These are the crown jewels — not statistical suggestions but arithmetic violations.

1. **Add-on orphan.** A 99458 with *zero* 99457 is structurally impossible (an add-on with no primary). **Note (correction #1, 2026-05-21):** the strict inversion `99458 > 99457` is *not* an impossibility — see bedrock relationship #1 as corrected — and is handled as a Tier 2 cohort-relative ratio outlier instead. On public CMS aggregates the orphan check fires on nothing (claims editing prevents orphans); it is kept correct for other data sources. See `ASSUMPTIONS.md` §4.
2. **Clinical-time impossibility.** `implied_minutes = Σ(code_count × code_minutes)` over the time-based codes. Flag when implied minutes exceed one **uniform, generous ceiling** — `clinical_staff_ceiling_fte` FTE-years (default 8 FTE = 960,000 min). A flag then means the billed time exceeds what even a large clinical team could log in a year — impossible regardless of how the NPI is staffed. **No individual/org split:** staffing is unknowable from public data and an "individual" NPI can direct clinical staff (CCM/RPM time codes are clinical-staff time); a single generous bar makes every flag unarguable. The most powerful check, and **family-agnostic** — it ports to CCM/PCM with no logic change (`FINDINGS_CCM.md`), so RPM is the first validated vertical, not a ceiling on the market.
3. **Setup/monitoring ratio.** 99453 (one-time setup) vs 99454 (ongoing monitoring) should bear a sane relationship. Flood of setups with little ongoing monitoring = churn-billing. Huge monitoring with implausibly few setups = phantom patients. **Demoted to Tier 2 (2026-05-21):** not an arithmetic impossibility on public data — confounded by CMS's ≤10-beneficiary row suppression (41 of 42 "phantom" flags fire on a suppressed 0) and by billing organisations splitting setup vs. monitoring billing across different NPIs. A genuine Tier 2 lead, not a Tier 1 spine. See `ASSUMPTIONS.md` §4.
4. **Device-supply ceiling.** Annual 99454 count / 12 implies a minimum active-patient panel. Cross-check against the NPI's total beneficiary count (from dataset #2). Implied RPM patients > total Medicare patients = impossible. **Needs the beneficiary-count column — see Assumption 2.** **Re-tuned 2026-05-21:** implemented as a per-beneficiary frequency ceiling. 99454 (once per 30 days) and 99457 (once per calendar month) have genuine ~13/year *calendar* ceilings and stay Tier 1. 99453 has no calendar ceiling (once *per device*) and a degenerate real distribution (point-mass at 1.0) — demoted to a Tier 2 lead (`setup_rate`). See `ASSUMPTIONS.md` §4.

### Tier 2 — cohort-relative statistical outliers

**Cohort construction (dimension stack):** taxonomy (NPPES specialty) × geography (state, or CBSA for density) × practice-size band (beneficiary volume). RPM-specific: build a **specialty-plausibility prior** — RPM legitimately concentrates in cardiology, endocrinology, primary care, nephrology. Taxonomies with *zero* legitimate physiologic-monitoring rationale (e.g., chiropractor) billing meaningful RPM = a Tier-1.5 flag on its own.

**The statistic:** within cohort, use **robust dispersion — median + MAD (median absolute deviation), or quantiles — NOT mean/SD.** Fraud fattens the tail and poisons the mean; using mean/SD lets fraudsters raise the bar meant to catch them. Score as robust z-equivalent: `(value − cohort_median) / (1.4826 × MAD)`. Thresholds **per-dimension**, not one composite, so the dossier can say *which* dimension is anomalous.

**Trend dimension:** year-over-year delta within NPI is among the strongest signals (e.g., RPM volume tripled in one vintage, especially from near-zero = fingerprint of a stood-up operation). Requires Layer 1 cross-vintage linkage.

### False-positive guards (what keeps the tool credible — maps to FOCUS "be judicious")

- **Small-number suppression.** Low-volume NPIs throw wild ratios on noise. Set minimum-volume floors below which Tier 2 flags are suppressed (Tier 1 can still fire, with a confidence haircut).
- **Legitimate-high-utilizer exclusion.** Real large RPM programs exist (big cardiology groups, value-based-care practices). Distinguish by **pattern coherence**: legit programs show sane setup→monitoring→time progressions + stable trends; fraud shows broken ratios or discontinuous spikes. **High absolute volume with coherent internal ratios should score DOWN, not up. Volume alone is never the flag — incoherence is.**
- **Cohort-of-one handling.** Rare-taxonomy NPIs may have no real peers. Don't fabricate a cohort; route to the specialty-plausibility prior and label the basis accordingly.
- **Multi-signal corroboration before escalation.** A single Tier 2 flag is a *lead*, not a case. Escalate to "case candidate" only on (a) a Tier 1 impossibility, or (b) convergence of multiple independent Tier 2 dimensions (e.g., volume outlier AND trend spike AND low-plausibility specialty).
- **Known-benign allowlist.** Maintain a cleared-outlier list (research practices, legit large programs) so you don't re-flag every vintage and erode trust.

Every Tier 1 flag and escalated Tier 2 convergence becomes a **node attribute** in the Layer 3 graph.

---

## 7. Layer 3 spec — the reassignment network

> **Rewritten 2026-05-21.** The original design built the graph on a `REFERS_TO` (referrer→supplier) edge from the DMEPOS PUF. Assumption 1 established that edge **does not exist in public data** — the published PUF carries `Tot_Suplrs` (a count) but no supplier NPI (`ASSUMPTIONS.md` §1). The connective-edge probe (`FINDINGS_EDGES.md`) then validated a replacement: **Part B reassignment**. Impossibility-flagged providers cluster into shared billing organizations **17× above chance** (p<0.0001). Layer 3 is built on that edge.

### Nodes
- **Providers** — individual NPIs. Each carries its Layer 2 results as attributes: Tier 1 impossibility flags, Tier 2 robust-z scores, trend deltas, specialty-plausibility prior. **The node-level flags are the spine of every Layer 3 case.**
- **Group PAC ID** — the billing organization an NPI reassigns Medicare billing rights to. A connective node, not a claims node.

### Edge — SHARES_GROUP_PACID
The single primary edge. Two providers are connected when they reassign billing to the same **Group PAC ID** (from the public CMS Revalidation Reassignment List — resolve the distribution URL at runtime, `DATA_SOURCES.md` §0).

A **reassignment cluster** is the set of providers under one Group PAC ID. Clusters are *explicit* — a `groupby` on Group PAC ID, not an inferred community. This is a real simplification over the original design: no community detection (Louvain/Leiden), no edge-weight inference. The billing organization is named in the data, and the total **group size** is a field in the reassignment file (load-bearing for Guard A).

Secondary edges (`SHARES_ADDRESS` from NPPES, `SHARES_SPONSOR` from Open Payments) are optional future enrichment — the reassignment edge alone is validated and sufficient for the first dossier; do not pull NPPES/Open Payments until a concrete need is shown.

### Structural pattern — the reassignment cluster
The unit of detection is the cluster: providers under a common Group PAC ID, some carrying Tier 1 impossibility flags. The detection question is **not** "is this cluster dense?" — every cluster is fully connected by construction — it is "does this billing organization contain a *statistically excessive concentration* of impossibility-flagged providers?"

### The two guards — first-class requirements, not post-filters

The most defamation-exposed false positive this engine can produce is **calling a legitimate billing company or MSO a fraud network**. Large legitimate billing companies and management-services organizations aggregate hundreds–thousands of providers under one Group PAC ID. The 17× clustering figure (`FINDINGS_EDGES.md`) is an *aggregate* signal — it does **not** mean any individual large cluster is fraudulent. Two guards are built into the escalation logic for exactly this reason.

**Guard B — node-flag convergence (the spine).** A cluster escalates to "case candidate" **only** when:
> (cluster membership) AND (≥ N members carry Tier 1 impossibility flags)

N is tunable (`config.cluster_min_flagged`, default 3, conservative). The Tier 1 impossibilities *are* the case; the cluster is corroboration. **Never escalate a cluster on topology, density, or size alone.** A cluster with strong internal density but zero node-level impossibility flags is not a candidate — by default it is a legitimate billing organization.

**Guard A — billing-company / MSO guard.** Guard B's absolute count is necessary but not sufficient: a large legitimate billing org accumulates Tier 1 flags simply at the population base rate (a 2,000-provider MSO at a ~0.7% base rate carries ~14 flagged members with no fraud at all). So escalation **also** requires the flagged count to be a **statistical excess** over what the group's size produces by chance — a Poisson upper-tail test, `P(≥ observed | λ = group_size × base_rate) ≤ config.cluster_pvalue_max` (default 0.01). Plus:
- A known-benign **Group PAC ID allowlist** (`config.benign_group_pacids`) — cleared organizations never escalate; the list grows as clusters are reviewed and cleared.
- **Cluster size is never itself a flag.** A larger group needs *proportionally more* flagged members to escalate, not fewer. A large legitimate billing company with coherent member behaviour — members at base-rate flag levels — scores *down*, not up. (The same principle as Layer 2's "volume alone is never a flag — incoherence is.")

Together: Guard B gates on the impossibility spine; Guard A ensures the spine is genuinely *concentrated*, not MSO accumulation. Escalation references node flags and statistical excess — never topology. False positives here are the most defamation-exposed kind the engine can produce; the guards exist for that reason.

### Output (per escalated cluster)
A case dossier (Layer 5): the Group PAC ID and billing-organization name; the N flagged providers with their **per-provider impossibility math** (the spine); summed dollar exposure; the concentration statistic (observed vs. expected, Poisson p); the mapped legal theory (coordinated false claims under 31 U.S.C. §3729, with the Group PAC ID as the billing entity); the reporting channel. Every claim is framed as a candidate for review (§3) — cluster membership alone is never a finding.

---

## 8. The four data assumptions to settle FIRST (before modeling)

These are **empirical checks, not design questions** — settle them by pulling real files and inspecting headers/samples, in priority order. A failure on an early one changes the architecture, so check those before building on them. Do all of these as pure schema/sample inspection; **no modeling until they clear.**

**Assumption 1 (most load-bearing — check first): DMEPOS PUF preserves the referrer→supplier pairing.**
- Pull the **"Detailed Data (By Referring Provider and HCPCS)"** file (detailed, not summary).
- Check: is there a supplier-NPI column in the same rows as the referrer-NPI column? Also confirm allowed-amount + service-count columns for edge weights.
- If yes → REFERS_TO is real/observed, graph stands. If collapsed → redesign Layer 3 around shared-address/sponsor edges. **~5-min column inspection, large consequence.**

**Assumption 2: RPM granularity in Physician & Other Practitioners file.**
- Pull most recent "by Provider and Service" (CY2023). Filter to 99453/99454/99457/99458.
- Check: each code appears as its own per-NPI row (not bundled into E/M rollup); both service-count AND beneficiary-count columns present (Check 4 needs beneficiary count).

**Assumption 3: cross-vintage entity linkage is stable.**
- Pull two consecutive vintages (CY2022 + CY2023), join on NPI, measure persistence rate + consistency of taxonomy/name on a sample.
- Not building linkage yet — just measuring whether NPI is stable enough for trustworthy trend deltas. (Trend + sudden-subgraph signals depend on this.)

**Assumption 4: impossibility checks fire cleanly (depends on 1–3).**
- Run the simplest Tier 1 check (99458 > 99457 inversion) across a real vintage; count flags.
- Pass condition: a **small, defensible** set (dozens–low hundreds), not tens of thousands. If it floods, thresholds/aggregation need work before the check is usable.

---

## 9. Pull list (download order)

Minimum first, enrichment later:
1. DMEPOS Referring Provider PUF — **Detailed Data (By Referring Provider and HCPCS)** → tests Assumption 1.
2. Medicare Physician & Other Practitioners — by Provider and Service, **CY2023** → tests Assumption 2.
3. Same file, **CY2022** → tests Assumption 3 (linkage).
4. **NPPES** full replacement file → taxonomy/address/entity type.
5. **Order and Referring** dataset → free hard-flag layer.
6. *(Hold)* Open Payments + LEIE → enrichment, after core holds.

---

## 10. The minimal end-to-end slice (first real deliverable)

> **Rewritten 2026-05-21** around the reassignment edge. Implemented in `scripts/run_slice.py`; results in `FINDINGS_SLICE.md`.

Build the **thinnest possible path to one dossier** — resist building the whole engine.

**Scope.** The original "one state" scope was a volume-reduction tactic. It is superseded: the Tier 1 impossibility flag set is *already tiny* nationally (~62 NPIs across RPM + CCM on real CY2024 data — 0.2% of billers), and reassignment clusters span states, so state-scoping would only fragment clusters. The slice scopes instead to **RPM + CCM time-codes, the national Tier 1 flag set** — already minimal, and the natural unit.

The path:
- Run the (re-tuned) Tier 1 impossibility checks on RPM and CCM/PCM time-codes → node flags.
- Pull Part B reassignment for the flagged NPIs → build `SHARES_GROUP_PACID` clusters.
- Apply **Guard A** (allowlist + Poisson excess over base rate) and **Guard B** (≥ N flagged members) — §7.
- Output **one dossier** on the top escalated cluster: the billing group, the N providers reassigning to it, the per-provider impossibility math (the spine), summed dollar exposure, the concentration statistic, the mapped legal theory.

The vivid, defensible dossier: *"Here is billing group (Group PAC ID X) — N providers reassign to it; Y of them bill arithmetically impossible clinical time [the math, per provider]; ~$Z Medicare allowed; the flagged concentration is p<0.001 vs. chance; all from public data."* The per-provider impossibility math is the spine; the cluster corroborates. One vivid example beats a half-built general engine.

---

## 11. Recommended build order

1. **Synthetic-data harness first.** Fabricated NPIs with *planted* fraud patterns (a known supplier mill, a known time-impossibility, a known sudden subgraph). Lets us build + unit-test all detection logic NOW, in parallel with slow real-data downloads, and doubles as the regression suite. This is the higher-leverage starting point — detection logic doesn't depend on the unverified file layouts.
2. **File-inspection scripts** that pull each file, dump schema, and report pass/fail on the four assumptions. Run against real downloads.
3. Wire verified real data into the harness-tested logic.
4. Build the minimal end-to-end slice (§10).

Suggested order within Layer work: build Layers 1–2 (defensible single-NPI flags) before Layer 3 (the graph). Building the graph first is more exciting and more fragile.

---

## 12. Constraints, principles, and open questions to carry forward

**Principles that must survive into code:**
- **Precision over volume.** The product's worth is a small set of highly defensible flags. (Maps directly to DOJ FOCUS's caution.)
- **Everything explainable.** No black box. Every flag decomposes into human-readable evidence. Sophisticated legal buyers won't file on a score they can't reconstruct.
- **Reproducibility.** Version data vintages; freeze snapshots; every dossier reproducible.
- **Outputs are leads, not verdicts.** Public data detects structure, never individual false claims. Frame all output as candidates-for-review. Defamation risk is real.
- **Volume alone is never a flag — incoherence is.** (The legit-high-utilizer guard.)

**Open questions / decisions deferred:**
- Edge-fidelity details in the *current* DMEPOS vintage (per-supplier pairing) — resolve via Assumption 1.
- RPM aggregation level in the current Physician & Other Practitioners vintage — resolve via Assumption 2.
- This is past nights-and-weekends scope; the graph layer especially wants someone with health-data-science depth → the co-founder/early-hire question is open and real.
- Which buyer to lead GTM with (offense plaintiff-firm vs. defense health-system) — deferred until the engine produces a dossier; the dossier itself will sharpen the pitch.

**Phase two (after slice one proves out):** telehealth controlled-substance prescribing (reuses Layers 1–2 + most of 3, primary dataset shifts to Part D); then MA risk-adjustment as a *defense-side* product running on the customer's own encounter data.

---

## 13. First actions in Claude Code

1. Scaffold the repo (Python project; plan for a graph DB dependency later).
2. Build the **synthetic-data harness** with planted fraud patterns + unit tests for Tier 1 checks (start: 99458 > 99457 inversion, then clinical-time impossibility).
3. Build the **file-inspection scripts** for the four assumptions (§8), ready to run against real downloads from the pull list (§9).
4. Implement Layer 2 detection logic against the synthetic data; get it passing tests.
5. Pull real files; run inspection scripts; settle the four assumptions.
6. Wire real data in; build the minimal end-to-end slice (§10) → produce the first dossier.
