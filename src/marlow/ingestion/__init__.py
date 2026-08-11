"""Layer 1 — ingestion & file inspection.

Two jobs at this stage:

  * `catalog` — resolve where a CMS dataset's *current* distribution lives, at
    runtime, from the data.cms.gov metadata catalog. CMS rotates vintage
    suffixes on every release, so download URLs are never hardcoded.
  * `inspect` — settle the four data assumptions (spec §8) by inspecting file
    schemas and samples. The assumptions are empirical checks; these inspectors
    answer them.
"""
from marlow.ingestion.inspect import (
    AssumptionResult,
    inspect_assumption_1,
    inspect_assumption_2,
    inspect_assumption_3,
    inspect_assumption_4,
)

__all__ = [
    "AssumptionResult",
    "inspect_assumption_1",
    "inspect_assumption_2",
    "inspect_assumption_3",
    "inspect_assumption_4",
]
