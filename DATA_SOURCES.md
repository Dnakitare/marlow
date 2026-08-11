# Data Sources & Access — DME/RPM Fraud-Network Detection Engine

> **Purpose.** Companion to `SPEC.md`. This document tells a Claude Code session exactly where every dataset lives, how to access it, the access pattern to use for each phase, and the known gotchas that will otherwise cost time. All sources are free and public. Read alongside SPEC.md §5 (data sources), §8 (the four assumptions), and §9 (pull list).
>
> Real CMS downloads go in `data/raw/`; derived snapshots in `data/processed/`. Both are git-ignored — they are multi-GB and are reproduced from a frozen manifest, not version-controlled. The repo ships no real data; `marlow.ingestion.catalog` resolves the current distribution URLs at runtime (see §0).

---

## 0. The one rule that prevents most breakage

**Do not hardcode dataset download URLs from documentation or from this file.** CMS rotates the vintage suffix on every release (the `RY24`, `20240530`-style date stamps), and an April 6, 2026 Federal Register notice announced a fresh open re-release of all these assets — so paths published before then may have changed. The robust pattern is always: **query the dataset's metadata/catalog endpoint at runtime for the latest distribution URL, then download.** This keeps the loader from breaking every time CMS publishes a new year. (See §6 for the API mechanics.)

> Implemented in `src/marlow/ingestion/catalog.py`: the *only* constant URL is the data.cms.gov DCAT catalog (`data.json`); every download URL is discovered from it. `python scripts/inspect_assumptions.py --catalog` exercises this live.

---

## 1. Source map at a glance

| Dataset | SPEC ref | Home system | Needed for |
|---------|----------|-------------|------------|
| Physician & Other Practitioners — by Provider and Service | #2 | data.cms.gov | RPM impossibility checks (Layer 2); Assumption 2 & 3 |
| Referring Provider DMEPOS PUF — Detailed (By Referring Provider and HCPCS) | #3 | data.cms.gov | Referral edges (Layer 3); Assumption 1 |
| DMEPOS by Supplier and Service | #3 (companion) | data.cms.gov | Supplier-side of the referral edge; Assumption 1 corroboration |
| Part D Prescribers — by Provider and Drug | #1 | data.cms.gov | Slice-two prescribing core |
| Order and Referring | #7 | data.cms.gov | Free eligibility hard-flag (Layer 3) |
| NPPES (NPI registry) | #4 | **download.cms.gov/nppes** (separate) | Taxonomy, address, entity type — cohorts + SHARES_ADDRESS nodes |
| Open Payments | #5 | **openpaymentsdata.cms.gov** (separate) | Kickback/AKS signal (SHARES_SPONSOR) — enrichment |
| LEIE (excluded individuals/entities) | #6 | **oig.hhs.gov** (HHS-OIG, not CMS) | Exclusion hard-flag — enrichment |
| SAM debarment | #6 | **sam.gov** (separate) | Debarment hard-flag — enrichment |

---

## 2. Primary source — data.cms.gov

Home for five of the datasets. All datasets there are **API-enabled** and also available as **bulk CSV** downloads. Use the API for cheap schema/sample inspection; use bulk CSV for full ingestion.

### 2a. Physician & Other Practitioners — by Provider and Service
- The DME/RPM **utilization core**. Per-NPI, per-HCPCS rows with service counts, **beneficiary counts**, provider charges, Medicare allowed amounts, place-of-service indicator.
- Your RPM codes **99453 / 99454 / 99457 / 99458** live here.
- **CRITICAL GOTCHA — DMEPOS exclusion:** This file *explicitly excludes claims processed by the DMEPOS MAC* (NCH claim type codes '71','72' only). So RPM/E&M-style services are here, but the actual **DME-supply claims are NOT** — those are in the DMEPOS files (§2b). Consequence for architecture:
  - RPM impossibility checks (Layer 2) → run on **this** file.
  - DME **network edges** (Layer 3) → come from the **DMEPOS** files, a different source. Do not expect to find supplier referral data here.
- Methodology PDF (read before writing the loader; filename vintage will vary): `data.cms.gov/sites/default/files/.../MUP_PHY_RY**_..._Methodology_508_*.pdf`.
- Pull **two consecutive vintages** (e.g., CY2022 + CY2023) for the Assumption 3 linkage check.

### 2b. Referring Provider DMEPOS PUF
- The **referral-edge source** — your Assumption 1 file (the single most important verification in the project).
- Has **three sub-files** — you want **"Detailed Data (By Referring Provider and HCPCS)"**, NOT the Provider Summary or Product Summary.
- Per the April 2026 Federal Register notice there is now also a **"DMEPOS by Supplier and Service"** file. **Pull both** the referring-provider Detailed file and the supplier file — together they're what let you determine whether the referrer↔supplier pairing is reconstructable (Assumption 1). Grab all DMEPOS variants since this verification gates the whole graph layer.
- Organized by NPI, HCPCS code, and supplier rental indicator; carries utilization, allowed amount, Medicare payment, submitted charges.

### 2c. Part D Prescribers — by Provider and Drug
- Slice-two prescribing core (per-NPI, per-drug fills + cost). Not needed for slice one; pull when telehealth-prescribing work begins.

### 2d. Order and Referring
- Free hard-flag eligibility list: clean NPI + legal-name list of practitioners eligible to order/refer in Medicare.
- Layer 3 use: an NPI appearing as a referrer in the DMEPOS PUF but **absent/ineligible here** = near-tautological Tier 1 graph flag.

---

## 3. NPPES (NPI registry) — separate system

- **Not** on data.cms.gov. Own download page: `download.cms.gov/nppes/NPI_Files.html` (referenced in the DMEPOS technical spec).
- Pull the **full replacement monthly file**.
- Provides: taxonomy/specialty, practice address, entity type (individual vs. org). Powers **cohort construction** (Layer 2) and **SHARES_ADDRESS nodes** (Layer 3).
- **Size warning:** the full file is multi-GB. Plan the download (stream to disk, don't load into memory whole). Address strings are messy — budget for normalization before building address nodes.
- Pull this **after** schema verification clears, when moving into actual cohort building.

---

## 4. Enrichment sources — pull AFTER the core slice holds

Not needed for the first dossier. Listed for completeness.

- **Open Payments** — `openpaymentsdata.cms.gov`. Bulk downloads by program year. Industry→provider transfers, NPI-keyed. Feeds the SHARES_SPONSOR edge / AKS layer.
- **LEIE (List of Excluded Individuals/Entities)** — published by **HHS-OIG** at `oig.hhs.gov`, not CMS. Downloadable CSV, updated monthly. Excluded provider still billing/referring = near-certain hit.
- **SAM debarment** — `sam.gov`. Federal debarment/exclusion records.

---

## 5. Developer entry point

- `developer.cms.gov` documents the data.cms.gov API: endpoints, query syntax, pagination.
- For the assumption-checks you can hit the API to pull **headers + a few hundred sample rows** without downloading multi-GB files first. This is the efficient way to settle Assumptions 1 and 2 (both answerable from column names + a sample).

---

## 6. Access pattern by phase (maps to SPEC §8–§11)

### Phase A — Settle assumptions cheaply (API-first, no big downloads)
1. **Discover the current distribution** — query the dataset's catalog/metadata endpoint on data.cms.gov for the latest distribution URL (don't hardcode). Confirm the current vintage label programmatically.
2. **Assumption 1** — pull schema + sample rows of the DMEPOS **Detailed (By Referring Provider and HCPCS)** file AND the **DMEPOS by Supplier** file. Check: is there a supplier-NPI column in the same rows as the referrer-NPI column, or is the pairing reconstructable across the two files? Confirm allowed-amount + service-count columns for edge weights.
3. **Assumption 2** — pull schema + sample of **Physician & Other Practitioners**, filter to 99453/99454/99457/99458. Check: each code is its own per-NPI row (not bundled into an E&M rollup); both **service-count AND beneficiary-count** columns present (Check 4 needs beneficiary count).
4. Both of the above are answerable in minutes from API samples — **do not** commit to full downloads to answer them.

### Phase B — Linkage check (needs full files)
5. **Assumption 3** — pull two consecutive **Physician & Other Practitioners** vintages as full CSVs; join on NPI; measure persistence rate + taxonomy/name consistency on a sample.

### Phase C — Detection on real data
6. **Assumption 4** — run the simplest Tier 1 check (99458 > 99457 inversion) across a real vintage; count flags; confirm a small/defensible set, not tens of thousands.
7. Pull **NPPES** full file for cohorts + address nodes.
8. Pull **Order and Referring** for the eligibility hard-flag.
9. Build the minimal end-to-end slice (SPEC §10): one state, RPM codes, one dossier.

### Note on build order
Per SPEC §11, the **synthetic-data harness** (planted fraud patterns + unit tests) is built first and in parallel — it does **not** depend on any of these downloads. The real-data access above runs alongside harness development, then real data is wired into harness-tested logic once verified.

---

## 7. Known gotchas (carry these into code)

1. **Rotating vintage suffixes** — never hardcode URLs; resolve via metadata endpoint at runtime (§0).
2. **DMEPOS MAC exclusion** — DME supply claims are NOT in Physician & Other Practitioners; they're in the separate DMEPOS files. RPM checks vs. DME edges come from different files (§2a).
3. **Three DMEPOS sub-files** — use the **Detailed (By Referring Provider and HCPCS)** one, plus the **by-Supplier** companion; ignore the summary files for edge-building.
4. **NPPES is multi-GB and lives on a different host** (`download.cms.gov/nppes`), not data.cms.gov; stream to disk; address strings need normalization.
5. **LEIE is HHS-OIG, not CMS** — different site, different cadence (monthly).
6. **~12–18 month data lag** — latest vintages are ~CY2023; the 2026 RPM rule change (SPEC §6) applies only to future vintages, so pin checks to the vintage's rules.
7. **FFS + Part D only** — these data miss commercial and straight Medicaid (~one-third of beneficiaries). State this in product; never imply full coverage.
8. **De-identified at beneficiary level** — detect structure, never individual false claims (SPEC §3 ethical line).

---

## 8. Quick reference — what each source proves or powers

- **Physician & Other Practitioners** → RPM Tier 1 impossibility checks; Assumptions 2 & 3.
- **DMEPOS Detailed + by-Supplier** → REFERS_TO edge; Assumption 1 (gates Layer 3 design).
- **NPPES** → cohorts (taxonomy/geography/size) + SHARES_ADDRESS nodes.
- **Order and Referring** → ineligible-referrer hard-flag.
- **Open Payments** → SHARES_SPONSOR edge / AKS signal.
- **LEIE + SAM** → exclusion/debarment hard-flags.
- **Part D Prescribers** → slice-two (telehealth prescribing).
