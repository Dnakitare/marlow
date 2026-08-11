"""Layer 5 (thin) — render a case dossier for an escalated reassignment cluster.

The impossibility math per provider is the spine of the dossier; the cluster is
the corroborating structure. Every claim is framed as a candidate for review,
never a verdict (SPEC §3).
"""
from __future__ import annotations

from dataclasses import dataclass

from marlow.network.clusters import ClusterAssessment


@dataclass(frozen=True)
class MemberEvidence:
    """The per-provider evidence behind one flagged cluster member."""

    npi: str
    specialty: str
    flags: tuple[tuple[str, str], ...]   # (check_name, human-readable explanation)
    estimated_allowed: float             # est. Medicare allowed $ for time codes


def _wrap(text: str, width: int = 70, indent: str = "      ") -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(indent + cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(indent + cur)
    return lines


def render_dossier(assessment: ClusterAssessment, members: list[MemberEvidence],
                   *, vintage: int, base_rate: float) -> str:
    c = assessment.cluster
    total_exposure = sum(m.estimated_allowed for m in members)
    bar = "=" * 74
    out: list[str] = [
        bar,
        "CASE DOSSIER — candidate for review (not a verdict)",
        f"Reassignment cluster: Group PAC ID {c.group_pac_id}"
        + (f'  "{c.group_name}"' if c.group_name else ""),
        bar,
        f"Vintage: CY{vintage}  ·  source: public CMS Physician & Other "
        "Practitioners + Revalidation Reassignment List",
        "",
        "THE CLUSTER",
        f"  Group PAC ID            : {c.group_pac_id}",
        f"  Billing organisation    : {c.group_name or '(name not in public file)'}",
        f"  Providers in the group  : {c.group_size}"
        + ("   [MSO-scale]" if assessment.mso_scale else ""),
        f"  Tier 1-flagged members  : {c.flagged_count}",
        f"  Concentration           : {c.flagged_count} flagged vs "
        f"{assessment.expected_flagged:.2f} expected at chance "
        f"(Poisson p={assessment.p_value:.1e})",
        "",
        "WHY THIS ESCALATED  —  both guards (SPEC §7)",
    ]
    out += _wrap(f"Guard B (node-flag convergence): {c.flagged_count} members "
                 f"carry Tier 1 impossibility flags — the spine of the case. "
                 f"The cluster corroborates; it never drives.", indent="  ")
    out += _wrap("Guard A (billing-company / MSO guard): not on the benign "
                 "allowlist, and the flagged concentration is a statistical "
                 "excess over the base rate — not the flagged members a large "
                 "legitimate billing org accumulates by chance.", indent="  ")
    out += ["", "THE EVIDENCE  —  per provider (the spine)"]
    for i, m in enumerate(members, start=1):
        out.append(f"  [{i}] NPI {m.npi}  ({m.specialty})   "
                   f"est. allowed ~${m.estimated_allowed:,.0f}")
        for check, explanation in m.flags:
            out.append(f"      [tier1/{check}]")
            out += _wrap(explanation)
    out += [
        "",
        "DOLLAR EXPOSURE",
        f"  Summed estimated Medicare allowed across the {len(members)} flagged "
        f"providers: ~${total_exposure:,.0f}",
    ]
    out += _wrap("Order-of-magnitude triage figure from public aggregate allowed "
                 "amounts — not an audited overpayment.", indent="  ")
    out += ["", "MAPPED LEGAL THEORY  —  candidate, for counsel"]
    out += _wrap("False Claims Act, 31 U.S.C. §3729: claims for time-based "
                 "services that exceed the hours the billing organisation's "
                 "clinicians could physically have worked. Multiple providers "
                 "under one Group PAC ID billing arithmetically impossible "
                 "patterns is the shape of a coordinated operation, not isolated "
                 "error — the Group PAC ID is the billing entity through which "
                 "the claims were submitted.", indent="  ")
    out += ["", "DISCLAIMER"]
    out += _wrap("Derived entirely from aggregated, de-identified public Medicare "
                 "data. This is a CANDIDATE FOR REVIEW — a pattern requiring "
                 "human (ideally counsel) judgement — never proof that any "
                 "specific claim was false. Cluster membership alone is never a "
                 "finding; the per-provider impossibilities are. (SPEC §3.)",
                 indent="  ")
    out.append(bar)
    return "\n".join(out)
