"""Synthetic Medicare data with planted, labelled fraud patterns.

The generator emits the four datasets the engine needs (spec §5), under the
column names CMS actually uses, populated with a coherent legitimate provider
population plus a fixed roster of planted fraud cases. Each planted case is
deterministic and carries the exact set of checks it must trip — so the tests
that consume this module *are* the regression suite.

Design rules that keep the harness honest:
  * Legitimate providers have internally coherent RPM ratios and gradual
    year-over-year growth. They must produce zero Tier 1 flags.
  * Planted cases are clean exemplars: each is engineered to trip one named
    check (and only the checks listed in its `PlantedCase`), so a test failure
    points at one detector.
  * Everything is seeded. `generate_dataset(seed=...)` is fully reproducible —
    the reproducibility principle (spec §12) starts here.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from marlow import schema
from marlow.reference import RPM_CODES
from marlow.schema import make_npi

# --------------------------------------------------------------------------
# Population parameters
# --------------------------------------------------------------------------

# Specialties where RPM is legitimate (all carry plausibility 1.0). Planted
# case P5 deliberately uses 'chiropractor', which is absent here.
LEGIT_TAXONOMIES = (
    "cardiology",
    "endocrinology",
    "primary care",
    "internal medicine",
    "family medicine",
    "nephrology",
)
STATES = ("TX", "FL", "CA", "NY", "GA", "OH", "NV")

# Non-RPM rows, so the file resembles a real one and Assumption 2 ("RPM
# appears as its own per-NPI row, not bundled into an E/M rollup") is testable.
EM_CODES = {
    "99213": ("Established patient office visit, low complexity", 90.0),
    "99214": ("Established patient office visit, moderate complexity", 130.0),
}

# DME HCPCS used on the referral edges.
DME_HCPCS = ("K0823", "E0260", "A4253", "E0601")


# --------------------------------------------------------------------------
# Public data structures
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class PlantedCase:
    """A fabricated fraud case with its required detection outcome."""

    npi: str
    pattern: str                       # short slug, e.g. 'addon_inversion'
    layer: str                         # 'tier1' | 'tier2' | 'graph' | 'hard_flag'
    description: str
    expected_tier1: tuple[str, ...] = ()   # tier1 check names that MUST fire
    expected_tier2: tuple[str, ...] = ()   # tier2 dimension names that MUST fire
    should_escalate: bool = False          # must reach "case candidate"
    escalate_basis: str = ""               # expected substring of the basis


@dataclass
class World:
    """One vintage of the public datasets, plus the planted roster."""

    vintage: int
    provider_service: pd.DataFrame     # dataset #2 — Physician & Other Practitioners
    nppes: pd.DataFrame                # dataset #4 — NPI registry subset
    dmepos: pd.DataFrame               # dataset #3 — DMEPOS referral edges
    order_referring: pd.DataFrame      # dataset #7 — order/refer eligibility
    reassignment: pd.DataFrame         # Revalidation Reassignment List — Layer 3 edge
    planted: list[PlantedCase] = field(default_factory=list)

    def planted_npis(self) -> set[str]:
        return {p.npi for p in self.planted}

    def find_planted(self, npi: str) -> PlantedCase | None:
        return next((p for p in self.planted if p.npi == npi), None)


@dataclass
class Dataset:
    """Two consecutive linked vintages — enough to exercise trend detection."""

    v2022: World
    v2023: World

    def worlds(self) -> dict[int, World]:
        return {2022: self.v2022, 2023: self.v2023}


# --------------------------------------------------------------------------
# Deterministic RNG helpers
# --------------------------------------------------------------------------

def _base_rng(seed: int, idx: int) -> np.random.Generator:
    """RNG for a provider's *stable* traits — identical across vintages."""
    return np.random.default_rng([seed, 1, idx])


def _vintage_rng(seed: int, idx: int, vintage: int) -> np.random.Generator:
    """RNG for a provider's per-vintage measurement noise."""
    return np.random.default_rng([seed, 2, vintage, idx])


# --------------------------------------------------------------------------
# Row builders
# --------------------------------------------------------------------------

def _ps_row(npi: str, ptype: str, state: str, code: str,
            srvcs: int, benes: int, desc: str, allowed: float) -> dict:
    return {
        schema.PS_NPI: npi,
        schema.PS_PROVIDER_TYPE: ptype,
        schema.PS_STATE: state,
        schema.PS_HCPCS: code,
        schema.PS_HCPCS_DESC: desc,
        schema.PS_TOT_BENES: int(benes),
        schema.PS_TOT_SRVCS: int(srvcs),
        schema.PS_ALLOWED: round(float(allowed), 2),
    }


def _rpm_rows(npi: str, ptype: str, state: str, rpm: dict[str, tuple[int, int]]) -> list[dict]:
    """Build provider_service rows for a provider's RPM codes."""
    rows = []
    for code, (srvcs, benes) in rpm.items():
        rc = RPM_CODES[code]
        rows.append(_ps_row(npi, ptype, state, code, srvcs, benes, rc.name, rc.allowed_amount))
    return rows


def _nppes_row(npi: str, entity: int, taxonomy: str, state: str, address: str) -> dict:
    return {
        schema.NPPES_NPI: npi,
        schema.NPPES_ENTITY_TYPE: entity,
        schema.NPPES_TAXONOMY: taxonomy,
        schema.NPPES_STATE: state,
        schema.NPPES_ADDRESS: address,
    }


# --------------------------------------------------------------------------
# Legitimate provider population
# --------------------------------------------------------------------------

def _legit_provider(seed: int, idx: int, vintage: int) -> tuple[list[dict], dict]:
    """Generate one coherent, legitimate RPM provider for a vintage.

    Returns (provider_service rows, nppes row). Traits are stable across
    vintages; only volume grows gradually, so the same NPI is linkable and its
    trend is benign.
    """
    npi = make_npi(100_000_000 + idx)
    base = _base_rng(seed, idx)
    noise = _vintage_rng(seed, idx, vintage)

    entity = 2 if base.random() < 0.70 else 1            # 70% organisations
    ptype = "Organization" if entity == 2 else "Individual"
    taxonomy = str(base.choice(LEGIT_TAXONOMIES))
    state = str(base.choice(STATES[:6]))                 # legit pop avoids NV

    base_panel = int(base.integers(80, 601) if entity == 2 else base.integers(20, 151))
    growth = base.uniform(1.03, 1.15)
    panel = max(5, round(base_panel * growth ** (vintage - 2022)))

    months = base.uniform(3.0, 9.0)        # avg months a patient is monitored
    new_rate = base.uniform(0.20, 0.45)    # new patients as a share of panel
    # 99458 add-on units billed per 99457 primary. Calibrated to real CY2024
    # data — the 99458/99457 ratio runs ~1.0-2.2 nationally (ASSUMPTIONS.md §4),
    # NOT below 1 as first assumed.
    addon_rate = base.uniform(1.0, 2.0)

    def noisy(x: float) -> int:
        return max(1, round(x * noise.uniform(0.90, 1.10)))

    new = max(1, round(panel * new_rate))
    patient_months = round(panel * months)

    s99453 = noisy(new)
    b99453 = max(1, round(s99453 * noise.uniform(0.95, 1.00)))   # ~1 setup per new patient
    s99454 = noisy(patient_months)
    s99457 = noisy(patient_months)
    s99458 = max(1, round(s99457 * addon_rate))
    b99458 = max(1, round(panel * noise.uniform(0.55, 0.90)))

    rpm = {
        "99453": (s99453, b99453),
        "99454": (s99454, panel),
        "99457": (s99457, panel),
        "99458": (s99458, b99458),
    }
    rows = _rpm_rows(npi, ptype, state, rpm)

    # A couple of non-RPM rows for realism.
    for code, (desc, allowed) in EM_CODES.items():
        em_srvcs = int(noise.integers(200, 2000))
        em_benes = int(noise.integers(100, min(800, em_srvcs)))
        rows.append(_ps_row(npi, ptype, state, code, em_srvcs, em_benes, desc, allowed))

    address = f"{100 + idx} Main St, {state}"
    return rows, _nppes_row(npi, entity, taxonomy, state, address)


# --------------------------------------------------------------------------
# Planted fraud roster
# --------------------------------------------------------------------------
# Each entry fully specifies a planted RPM-billing case. `rpm` is the default
# code -> (services, beneficiaries) map; `rpm_overrides` replaces it for a
# specific vintage (used by the trend cases P7/P8).

def _planted_specs() -> list[dict]:
    return [
        dict(
            idx=1, pattern="addon_orphan", layer="tier1",
            entity=2, taxonomy="cardiology", state="TX",
            description="Bills 99458 add-on units with zero 99457 primaries — an "
                        "add-on with no primary code, structurally impossible. "
                        "(Real public CMS data never contains orphans — claims "
                        "editing prevents them — so the harness plants one to "
                        "exercise the check.)",
            rpm={"99453": (70, 65), "99454": (900, 150), "99458": (450, 130)},
            expected_tier1=("addon_orphan",), expected_tier2=(),
            should_escalate=True, escalate_basis="addon_orphan",
        ),
        dict(
            idx=2, pattern="clinical_time_impossibility", layer="tier1",
            entity=1, taxonomy="primary care", state="FL",
            description="Bills 99457+99458 monitoring time implying far more "
                        "minutes than even a large clinical team could log in a "
                        "year — exceeds the clinical-time ceiling several times "
                        "over.",
            rpm={"99453": (400, 380), "99454": (80000, 7000),
                 "99457": (80000, 7000), "99458": (40000, 5000)},
            expected_tier1=("clinical_time_impossibility",), expected_tier2=(),
            should_escalate=True, escalate_basis="clinical_time_impossibility",
        ),
        dict(
            idx=3, pattern="device_supply_ceiling", layer="tier1",
            entity=2, taxonomy="endocrinology", state="TX",
            description="99454 device-supply services per beneficiary far exceed "
                        "the ~13/year the 30-day billing cadence allows — phantom "
                        "patient panel.",
            rpm={"99453": (350, 340), "99454": (30000, 800),
                 "99457": (6000, 800), "99458": (2500, 600)},
            expected_tier1=("device_supply_ceiling",), expected_tier2=(),
            should_escalate=True, escalate_basis="device_supply_ceiling",
        ),
        dict(
            idx=4, pattern="setup_monitoring_ratio", layer="tier2",
            entity=2, taxonomy="family medicine", state="CA",
            description="A flood of one-time 99453 setups with little ongoing "
                        "99454 monitoring — churn billing. A Tier 2 lead: the "
                        "demoted setup/monitoring check (confounded on public "
                        "data by row suppression and cross-NPI billing).",
            rpm={"99453": (5200, 5000), "99454": (4000, 700),
                 "99457": (3500, 700), "99458": (900, 300)},
            expected_tier1=(), expected_tier2=("setup_monitoring_ratio",),
            should_escalate=False, escalate_basis="",
        ),
        dict(
            idx=5, pattern="specialty_implausible", layer="tier2",
            entity=2, taxonomy="chiropractor", state="NV",
            description="A chiropractor billing meaningful RPM volume. Ratios are "
                        "coherent (no Tier 1), but the specialty has no "
                        "physiologic-monitoring rationale.",
            rpm={"99453": (180, 175), "99454": (1600, 300),
                 "99457": (1500, 300), "99458": (2250, 250)},
            expected_tier1=(), expected_tier2=("specialty_implausible",),
            should_escalate=True, escalate_basis="implausible specialty",
        ),
        dict(
            idx=6, pattern="volume_outlier_coherent", layer="tier2",
            entity=2, taxonomy="cardiology", state="TX",
            description="A genuinely large cardiology RPM program: a cohort volume "
                        "outlier, but every internal ratio is coherent and the "
                        "trend is stable. The legit-high-utilizer guard must keep "
                        "this from escalating — volume alone is never the flag.",
            rpm={"99453": (850, 820), "99454": (16500, 2400),
                 "99457": (16000, 2400), "99458": (24000, 2000)},
            expected_tier1=(), expected_tier2=("volume",),
            should_escalate=False, escalate_basis="",
        ),
        dict(
            idx=7, pattern="trend_onset", layer="tier2",
            entity=2, taxonomy="internal medicine", state="GA",
            description="Near-zero RPM in the prior vintage, a full-scale program "
                        "the next — the fingerprint of a stood-up operation.",
            rpm={"99453": (600, 580), "99454": (9000, 1500),
                 "99457": (8500, 1500), "99458": (12750, 1100)},
            rpm_overrides={2022: {"99453": (8, 8), "99454": (30, 6),
                                  "99457": (25, 6), "99458": (38, 5)}},
            expected_tier1=(), expected_tier2=("trend_onset",),
            should_escalate=True, escalate_basis="trend_onset",
        ),
        dict(
            idx=8, pattern="convergence", layer="tier2",
            entity=2, taxonomy="family medicine", state="CA",
            description="A 5x year-over-year jump in monitoring volume AND an "
                        "add-on ratio far above the cohort — two independent "
                        "Tier 2 dimensions converge into a case candidate.",
            rpm={"99453": (280, 270), "99454": (8500, 850),
                 "99457": (9000, 850), "99458": (36000, 800)},
            rpm_overrides={2022: {"99453": (110, 105), "99454": (1900, 360),
                                  "99457": (1800, 360), "99458": (2700, 340)}},
            expected_tier1=(), expected_tier2=("trend_growth", "addon_ratio"),
            should_escalate=True, escalate_basis="convergence",
        ),
        dict(
            idx=11, pattern="addon_ratio_outlier", layer="tier2",
            entity=2, taxonomy="nephrology", state="OH",
            description="A coherent, mid-volume RPM program whose 99458/99457 "
                        "ratio (4.5) sits far above its cohort — implausibly "
                        "time-intensive monitoring billed across the panel. One "
                        "Tier 2 dimension: a lead, not a case.",
            rpm={"99453": (260, 250), "99454": (1300, 240),
                 "99457": (1200, 240), "99458": (5400, 220)},
            expected_tier1=(), expected_tier2=("addon_ratio",),
            should_escalate=False, escalate_basis="",
        ),
        dict(
            idx=12, pattern="setup_rate_outlier", layer="tier2",
            entity=2, taxonomy="primary care", state="OH",
            description="Bills 99453 device setup 6x per beneficiary — re-billed "
                        "setups (churn). Not arithmetically impossible (device "
                        "count is unbounded), so a Tier 2 lead, not Tier 1. The "
                        "demoted device-supply check.",
            rpm={"99453": (3000, 500), "99454": (3000, 480),
                 "99457": (2800, 480), "99458": (4000, 450)},
            expected_tier1=(), expected_tier2=("setup_rate",),
            should_escalate=False, escalate_basis="",
        ),
    ]


def _planted_provider(spec: dict, vintage: int) -> tuple[list[dict], dict, PlantedCase]:
    """Materialise a planted billing case for one vintage."""
    npi = make_npi(900_000_000 + spec["idx"])
    ptype = "Organization" if spec["entity"] == 2 else "Individual"
    rpm = spec.get("rpm_overrides", {}).get(vintage, spec["rpm"])
    rows = _rpm_rows(npi, ptype, spec["state"], rpm)
    # One E/M row, so planted providers are not trivially separable by shape.
    em_desc, em_allowed = EM_CODES["99214"]
    rows.append(_ps_row(npi, ptype, spec["state"], "99214",
                        srvcs=60, benes=45, desc=em_desc, allowed=em_allowed))
    nppes = _nppes_row(npi, spec["entity"], spec["taxonomy"], spec["state"],
                       f"Planted Suite {spec['idx']}, {spec['state']}")
    case = PlantedCase(
        npi=npi, pattern=spec["pattern"], layer=spec["layer"],
        description=spec["description"],
        expected_tier1=spec["expected_tier1"], expected_tier2=spec["expected_tier2"],
        should_escalate=spec["should_escalate"], escalate_basis=spec["escalate_basis"],
    )
    return rows, nppes, case


# --------------------------------------------------------------------------
# Graph-layer plants — supplier mill + ineligible referrer
# --------------------------------------------------------------------------
# Detection of these is Layer 3 / hard-flag work. The *data* is planted now so
# the harness is ready when those layers are built (spec §11). Only the
# ineligible-referrer hard flag is detectable in this slice.

SHELL_ADDRESS = "500 Shell Plaza Ste 200, Houston TX"
_MILL_SUPPLIER_NPI = make_npi(900_000_009)
_INELIGIBLE_REFERRER_NPI = make_npi(900_000_010)


def _dme_edge(rfr: str, suplr: str, hcpcs: str, srvcs: int, allowed: float) -> dict:
    return {
        schema.DME_RFR_NPI: rfr,
        schema.DME_SUPLR_NPI: suplr,
        schema.DME_HCPCS: hcpcs,
        schema.DME_TOT_SRVCS: int(srvcs),
        schema.DME_ALLOWED: round(float(allowed), 2),
    }


def _build_dmepos_and_supplements(
    seed: int, legit_npis: list[str]
) -> tuple[pd.DataFrame, list[dict], pd.DataFrame, list[PlantedCase]]:
    """Build the DMEPOS referral edges plus supplemental NPPES rows and the
    Order-and-Referring eligibility list. Returns
    (dmepos, extra_nppes_rows, order_referring, graph_planted_cases).
    """
    rng = np.random.default_rng([seed, 7])
    edges: list[dict] = []
    extra_nppes: list[dict] = []
    eligible: list[str] = []

    legit_suppliers = [make_npi(700_000_001 + i) for i in range(10)]
    for i, sup in enumerate(legit_suppliers):
        extra_nppes.append(_nppes_row(
            sup, 2, "durable medical equipment & supplies", "TX",
            f"{200 + i} Industrial Way, TX"))

    # Legitimate referrers: the first 50 billing providers, each spread across
    # several suppliers (legit referral behaviour is diffuse).
    legit_referrers = legit_npis[:50]
    for rfr in legit_referrers:
        eligible.append(rfr)
        n_sup = int(rng.integers(2, 6))
        for sup in rng.choice(legit_suppliers, size=n_sup, replace=False):
            for hcpcs in rng.choice(DME_HCPCS, size=int(rng.integers(1, 3)), replace=False):
                edges.append(_dme_edge(rfr, str(sup), str(hcpcs),
                                       int(rng.integers(5, 150)),
                                       float(rng.uniform(50, 900))))

    # Planted supplier mill: one supplier fed by 16 referrers, 6 of whom share
    # a shell address with the supplier, and all of whom refer ONLY to it.
    extra_nppes.append(_nppes_row(_MILL_SUPPLIER_NPI, 2,
                                  "durable medical equipment & supplies",
                                  "TX", SHELL_ADDRESS))
    mill_referrers = [make_npi(710_000_001 + i) for i in range(16)]
    for i, rfr in enumerate(mill_referrers):
        eligible.append(rfr)  # mills typically use real, complicit physicians
        address = SHELL_ADDRESS if i < 6 else f"{900 + i} Outpost Rd, TX"
        extra_nppes.append(_nppes_row(rfr, 1, "primary care", "TX", address))
        for hcpcs in rng.choice(DME_HCPCS, size=int(rng.integers(1, 3)), replace=False):
            edges.append(_dme_edge(rfr, _MILL_SUPPLIER_NPI, str(hcpcs),
                                   int(rng.integers(200, 600)),
                                   float(rng.uniform(400, 1200))))

    # Planted ineligible referrer: appears as a referrer but is absent from the
    # Order-and-Referring eligibility list — a near-tautological hard flag.
    extra_nppes.append(_nppes_row(_INELIGIBLE_REFERRER_NPI, 1, "podiatry", "FL",
                                  "12 Greywater Ct, FL"))
    for sup in rng.choice(legit_suppliers, size=2, replace=False):
        edges.append(_dme_edge(_INELIGIBLE_REFERRER_NPI, str(sup), "E0260",
                               int(rng.integers(20, 90)),
                               float(rng.uniform(100, 500))))

    dmepos = pd.DataFrame(edges)
    order_referring = pd.DataFrame(
        {schema.ORD_NPI: eligible, schema.ORD_DME_ELIGIBLE: "Y"}
    )

    graph_cases = [
        PlantedCase(
            npi=_MILL_SUPPLIER_NPI, pattern="supplier_mill", layer="graph",
            description="A DME supplier fed by 16 referrers, 6 sharing a shell "
                        "address with it, every referrer concentrated 100% onto "
                        "this supplier. Layer 3 target — data planted, detection "
                        "not yet built.",
        ),
        PlantedCase(
            npi=_INELIGIBLE_REFERRER_NPI, pattern="ineligible_referrer",
            layer="hard_flag",
            description="An NPI appearing as a DME referrer while absent from the "
                        "Order-and-Referring eligibility list.",
            should_escalate=True, escalate_basis="ineligible referrer",
        ),
    ]
    return dmepos, extra_nppes, order_referring, graph_cases


# --------------------------------------------------------------------------
# Layer 3 plant — reassignment cluster + benign MSO
# --------------------------------------------------------------------------
# The Layer 3 connective edge is SHARES_GROUP_PACID (Part B reassignment). The
# harness plants one fraud cluster (a small group whose members carry Tier 1
# impossibility flags — must escalate) and one benign MSO (a large group of
# coherent legit providers — must NOT escalate; exercises Guard A).

_FRAUD_GROUP_PACID = "8800000001"
_MSO_GROUP_PACID = "8800000002"


def _build_reassignment(legit_npis: list[str],
                        planted: list[PlantedCase]) -> tuple[pd.DataFrame, PlantedCase]:
    """Synthetic Part B reassignment table + the planted reassignment-cluster case.

    NOTE: real CMS reassignment is keyed by individual NPIs. The harness places
    the planted billing NPIs into reassignment groups to exercise the Layer 3
    cluster + guard logic, which operates purely on (NPI, Group PAC ID)
    membership and is entity-agnostic.
    """
    tier1_npis = [p.npi for p in planted if p.expected_tier1]   # the impossibilities
    other_billing = [p.npi for p in planted
                     if p.layer in ("tier1", "tier2") and p.npi not in set(tier1_npis)]
    rows: list[dict] = []

    def emit(npis: list[str], gid: str, name: str) -> None:
        for npi in npis:
            rows.append({
                schema.REASGN_NPI: npi, schema.REASGN_GROUP_PACID: gid,
                schema.REASGN_GROUP_NAME: name,
                schema.REASGN_GROUP_SIZE: len(npis),
                schema.REASGN_RECORD_TYPE: "Reassignment",
            })

    # Fraud cluster: the Tier 1 impossibility cases + 4 legit, one small group.
    emit(tier1_npis + legit_npis[:4], _FRAUD_GROUP_PACID, "Beacon Care Billing LLC")
    # Benign MSO: many legit providers, zero impossibility cases.
    emit(legit_npis[4:154], _MSO_GROUP_PACID, "Statewide Practice Management Inc")
    # Other planted billing cases -> their own small groups (no Tier 1 flags).
    cursor = 154
    for i, npi in enumerate(other_billing):
        emit([npi] + legit_npis[cursor:cursor + 2], f"880001{i:04d}", f"Group {i:03d}")
        cursor += 2
    # Remaining legit providers -> ordinary small groups.
    rest = legit_npis[cursor:]
    for i in range(0, len(rest), 5):
        emit(rest[i:i + 5], f"880002{i:04d}", f"Group {i:04d}")

    case = PlantedCase(
        npi=_FRAUD_GROUP_PACID, pattern="reassignment_cluster", layer="network",
        description="A small billing group (Group PAC ID) whose members carry "
                    "Tier 1 impossibility flags — a reassignment cluster. "
                    "Escalates via node-flag convergence (Guard B); the cluster "
                    "corroborates, never drives.",
        should_escalate=True, escalate_basis="reassignment cluster",
    )
    return pd.DataFrame(rows), case


# --------------------------------------------------------------------------
# Top-level generation
# --------------------------------------------------------------------------

def generate_world(vintage: int, *, seed: int = 42, n_legit: int = 300) -> World:
    """Generate one vintage of all four datasets with the full planted roster."""
    if n_legit < 50:
        raise ValueError("n_legit must be >= 50 (the DMEPOS layer reuses 50 referrers)")

    ps_rows: list[dict] = []
    nppes_rows: list[dict] = []
    legit_npis: list[str] = []

    for idx in range(n_legit):
        rows, nppes = _legit_provider(seed, idx, vintage)
        ps_rows.extend(rows)
        nppes_rows.append(nppes)
        legit_npis.append(rows[0][schema.PS_NPI])

    planted: list[PlantedCase] = []
    for spec in _planted_specs():
        rows, nppes, case = _planted_provider(spec, vintage)
        ps_rows.extend(rows)
        nppes_rows.append(nppes)
        planted.append(case)

    dmepos, extra_nppes, order_referring, graph_cases = _build_dmepos_and_supplements(
        seed, legit_npis)
    nppes_rows.extend(extra_nppes)
    planted.extend(graph_cases)

    reassignment, reasgn_case = _build_reassignment(legit_npis, planted)
    planted.append(reasgn_case)

    return World(
        vintage=vintage,
        provider_service=pd.DataFrame(ps_rows),
        nppes=pd.DataFrame(nppes_rows),
        dmepos=dmepos,
        order_referring=order_referring,
        reassignment=reassignment,
        planted=planted,
    )


def generate_dataset(*, seed: int = 42, n_legit: int = 300) -> Dataset:
    """Generate two consecutive linked vintages (CY2022 + CY2023)."""
    return Dataset(
        v2022=generate_world(2022, seed=seed, n_legit=n_legit),
        v2023=generate_world(2023, seed=seed, n_legit=n_legit),
    )
