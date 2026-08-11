# Marlow — Project State

> **Start here.** One-page orientation and current status. Everything below is
> detailed in the documents indexed at the end — this page is the front door,
> not a substitute for them. Last updated 2026-05-21.

## What Marlow is

A B2B analytics engine that screens **public** Medicare data to surface
candidate healthcare-fraud *networks* in the DME / RPM / CCM space and produces
defensible, evidence-backed case dossiers. Sold two ways off one engine —
offense (qui tam / False Claims Act plaintiff firms) and defense (health systems
self-auditing). Outputs are **candidates for review, never verdicts** (§3 of
`SPEC.md`). Full thesis and wedge reasoning: `SPEC.md` §1–§3.

## Current state (2026-05-21)

Runs end-to-end on real CMS data (CY2022–CY2024). **48 tests pass.** Stack is
`pandas` + `numpy` only.

| Layer | State |
|-------|-------|
| 1 — Ingestion: runtime CMS-catalog resolver + 4 assumption inspectors | Built |
| 2 — Node detection: 3 Tier-1 impossibility checks, 6 Tier-2 dimensions, convergence | Built & tested |
| 3 — Reassignment network: clusters + Guard A/B | Built & tested |
| 5 — Case dossier renderer | Built |
| Synthetic harness (13 planted patterns; the regression suite) | Built |

`evidence_memo.html` — a counsel-facing evidence memo for the [ORG-A]
lead — is drafted (identifiers held as placeholders).

## The headline findings (the bottom line)

- **The four data assumptions** settled against real data: A1 **fail** (no
  referrer→supplier edge in the public DMEPOS PUF → Layer 3 was redesigned
  around Part B reassignment); A2 pass; A3 qualified; A4 mixed.
- **Three spec-claimed "Tier 1 impossibilities" were demoted to Tier 2** after
  failing real-data tests — add-on inversion, the 99453 device ceiling, and
  setup/monitoring ratio. Tier 1 is now three genuine clock/calendar
  impossibilities only: `addon_orphan`, `clinical_time_impossibility`,
  `device_supply_ceiling`.
- **The clinical-time check generalizes** — ported to CCM/PCM with zero logic
  change. RPM is the first validated vertical, not the whole market.
- **The connective-edge thesis is confirmed** — impossibility-flagged providers
  cluster ~17× above chance via shared Part B reassignment (Group PAC IDs).
- **The end-to-end slice produced one defensible dossier** — "[ORG-A]", spined on the clinical-time check.
- **National throughput is single-case scale.** At current precision-first
  thresholds the 3-year backtest (CY2022/23/24) escalated **0, 0, 1** networks —
  one escalated network in three years, **not a renewable pipeline.** [ORG-A]'s lead provider is a *3-year persistent* impossibility
  (3.3× → 16.7× → 15.5×), which makes that single case strong. The growing
  signal is node-level: individual impossibility flags went 5 → 9 → 16.
- **Business read:** the network engine is a "find the one big operation" tool,
  not a recurring lead source; the node-level funnel is small but growing.

## What's open / next

- **Layer 3 cluster unit** should be the connected-component of co-flagged
  providers, not the Group PAC ID — currently only deduped in the measurement
  scripts (`run_throughput.py`, `run_backtest.py`), not in `network/clusters.py`.
- **Guard A allowlist** — seed it with known-benign Group PAC IDs as clusters
  are reviewed and cleared.
- **GTM decision** — offense vs. defense as the lead buyer, now informed by the
  narrow funnel.
- **The [ORG-A] lead** → counsel (use the locally generated `evidence_memo.html`; not in version control).
- **Phase two** — telehealth controlled-substance prescribing (Part D), reusing
  Layers 1–2.

## Document index

| Document | Contents |
|----------|----------|
| `SPEC.md` | Full design — five layers, the wedge, the reassignment Layer 3, §10 slice |
| `DATA_SOURCES.md` | CMS datasets, runtime URL resolution, access patterns, gotchas |
| `ASSUMPTIONS.md` | The four assumptions + every Tier-1 correction, dated |
| `FINDINGS_CCM.md` | The clinical-time signal generalizes to CCM/PCM |
| `FINDINGS_EDGES.md` | Connective-edge probe — reassignment clustering is real (17×) |
| `FINDINGS_SLICE.md` | The end-to-end slice and the first dossier |
| `FINDINGS_THROUGHPUT.md` | National funnel — single-case scale |
| `FINDINGS_BACKTEST.md` | 3-year backtest — renewable vs. one-and-done |
| `README.md` | Repo orientation, quickstart, layout |
| `evidence_memo.html` | Counsel-facing memo (LOCAL ONLY — gitignored, names a real party) |
