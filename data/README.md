# data/

Real CMS downloads live here — `data/raw/` for source files, `data/processed/`
for derived snapshots. Both are git-ignored (multi-GB; reproduced from a frozen
manifest, not version-controlled). The repo ships no real data.

**The data-sources guide moved to [`../DATA_SOURCES.md`](../DATA_SOURCES.md)** —
where every dataset lives, how to access it, the access pattern per phase, and
the known gotchas. `marlow.ingestion.catalog` resolves current distribution
URLs at runtime; nothing here is hardcoded.
