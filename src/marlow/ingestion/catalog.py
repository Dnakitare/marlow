"""Runtime resolution of CMS dataset distribution URLs.

The one rule that prevents most breakage (Data Sources doc §0): **never
hardcode a CMS download URL.** CMS rotates the vintage suffix on every release,
and the April 2026 Federal Register re-release moved paths again. Instead,
query the data.cms.gov DCAT catalog at runtime and pick the current
distribution.

Only the *catalog* endpoint is constant here. Every download URL is discovered.

The catalog-parsing functions are pure and unit-tested against a fixture; the
single network function (`fetch_catalog`) is a thin, stdlib-only wrapper so the
module imports and tests without a network.
"""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass

# The DCAT-US catalog. This is the *only* constant URL — everything else is
# resolved from what it returns.
DATA_CMS_CATALOG_URL = "https://data.cms.gov/data.json"

# NPPES is not in the data.cms.gov catalog — it lives on a different host and is
# published as a monthly full-replacement ZIP. Resolving it means scraping this
# page; kept as a documented constant, not a hardcoded file URL.
NPPES_DOWNLOAD_PAGE = "https://download.cms.gov/nppes/NPI_Files.html"

# Best-effort title substrings for catalog search. Matched case-insensitively
# as substrings against live catalog titles — verify with `find_datasets` /
# the `--list` CLI option, since CMS wording drifts between releases.
DATASET_TITLE_HINTS: dict[str, str] = {
    "physician_service": "Physician & Other Practitioners",
    "dmepos_referring": "Referring Provider",
    "dmepos_supplier": "Durable Medical Equipment, Devices & Supplies",
    "order_referring": "Order and Referring",
    "part_d_prescribers": "Part D Prescribers",
}


@dataclass(frozen=True)
class Distribution:
    """One downloadable file belonging to a catalog dataset."""

    title: str
    download_url: str
    media_type: str
    description: str = ""


@dataclass(frozen=True)
class CatalogEntry:
    """One dataset in the CMS catalog, with its distributions."""

    title: str
    identifier: str
    modified: str                       # ISO date string; "" if absent
    distributions: tuple[Distribution, ...]


# --------------------------------------------------------------------------
# Pure parsing / selection — unit-testable without a network
# --------------------------------------------------------------------------

def parse_catalog(catalog_json: dict) -> list[CatalogEntry]:
    """Parse a DCAT-US catalog document into `CatalogEntry` records."""
    entries: list[CatalogEntry] = []
    for ds in catalog_json.get("dataset", []):
        # DCAT puts direct file links under `downloadURL` and API/landing
        # endpoints under `accessURL`; CMS uses both, so accept either.
        dists = tuple(
            Distribution(
                title=d.get("title", ""),
                download_url=d.get("downloadURL") or d.get("accessURL", ""),
                media_type=d.get("mediaType", ""),
                description=d.get("description", ""),
            )
            for d in ds.get("distribution", [])
            if d.get("downloadURL") or d.get("accessURL")
        )
        entries.append(CatalogEntry(
            title=ds.get("title", ""),
            identifier=ds.get("identifier", ""),
            modified=ds.get("modified", ""),
            distributions=dists,
        ))
    return entries


def find_datasets(entries: list[CatalogEntry], title_contains: str) -> list[CatalogEntry]:
    """All catalog entries whose title contains `title_contains` (case-insensitive),
    newest first by `modified`."""
    needle = title_contains.lower()
    matched = [e for e in entries if needle in e.title.lower()]
    return sorted(matched, key=lambda e: e.modified, reverse=True)


def pick_distribution(entry: CatalogEntry, media_type: str = "csv") -> Distribution | None:
    """Pick a distribution from an entry whose media type matches `media_type`
    (substring, case-insensitive). Falls back to the first distribution."""
    needle = media_type.lower()
    for dist in entry.distributions:
        if needle in dist.media_type.lower() or dist.download_url.lower().endswith(f".{needle}"):
            return dist
    return entry.distributions[0] if entry.distributions else None


def resolve_latest(entries: list[CatalogEntry], title_contains: str,
                   media_type: str = "csv") -> tuple[CatalogEntry, Distribution]:
    """Resolve the newest dataset matching `title_contains` and its distribution.

    Raises LookupError if nothing matches — callers should surface that rather
    than fall back to a stale hardcoded URL.
    """
    matches = find_datasets(entries, title_contains)
    if not matches:
        raise LookupError(
            f"No CMS catalog dataset matches '{title_contains}'. CMS wording may "
            f"have changed — list catalog titles and adjust the search hint."
        )
    for entry in matches:                       # newest first
        dist = pick_distribution(entry, media_type)
        if dist is not None:
            return entry, dist
    raise LookupError(
        f"Datasets matched '{title_contains}' but none had a downloadable "
        f"distribution of type '{media_type}'."
    )


# --------------------------------------------------------------------------
# Network — the only function that touches the wire
# --------------------------------------------------------------------------

def fetch_catalog(url: str = DATA_CMS_CATALOG_URL, *, timeout: int = 60) -> dict:
    """GET and parse the CMS DCAT catalog. Network call — keep it at the edges."""
    req = urllib.request.Request(url, headers={"User-Agent": "marlow-ingestion/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (trusted host)
        return json.loads(resp.read().decode("utf-8"))


def resolve(title_contains: str, *, media_type: str = "csv",
            catalog_url: str = DATA_CMS_CATALOG_URL) -> tuple[CatalogEntry, Distribution]:
    """Fetch the live catalog and resolve a dataset's current distribution."""
    return resolve_latest(parse_catalog(fetch_catalog(catalog_url)),
                          title_contains, media_type)
