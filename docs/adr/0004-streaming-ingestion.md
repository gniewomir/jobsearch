# ADR 0004: Streaming per-offer ingestion — database-side dedup

## Decisions

- the pipeline upserts each accepted offer the moment it arrives (period
  and keyword gates, then markdownify, then `OfferRepository.upsert`),
  with no materialized accepted list and no in-memory grouping stage
- deduplication is solely the database's `UNIQUE (company_slug,
  position_slug)` upsert; `slugify` (the identity form stored as those
  columns) lives in `app/cli/main.py` next to the `OfferRecord`
  conversion that uses it
- scrape data on conflict uses most-recent-encounter wins (within a run
  and across runs); urls still accumulate via `INSERT OR IGNORE`
- a board crash fails the whole run (`asyncio.gather`); every offer
  already committed stays in the database — a rerun resumes via upserts
  and the HTTP cache
- commits stay per offer — deliberate crash resilience, not a bug

## Why

- a broken mid-scrape run previously discarded the whole run's work;
  streaming keeps partials. Painfull, if search criteria where very wide
- holding every accepted offer (raw HTML descriptions, including
  duplicates) until a post-scrape storage loop was O(n) on the dominant
  payload; streaming keeps memory O(1) per offer in flight
- the in-memory deduplicator and the UNIQUE upsert both encoded the same
  identity — the pipeline stage was redundant once streaming removed the
  need to group before writing

## Trade-off accepted

- "first occurrence (deterministic `BOARDS` merge order) wins" is
  replaced by most-recent-encounter wins: which board's description /
  dates / job_id is stored is timing-dependent under concurrent
  scraping. Cosmetic — all urls are kept, identity and curated status
  are stable, score is recomputed after the run anyway. This matches
  the cross-run refresh the upsert already performed.
