-- Job offers (see app/db/repositories/offers.py).
-- Identity is the dedup identity — (company_slug, position_slug),
-- the slugified company + position (app/cli/dedup's slugify) — so the
-- same job posted across boards is one row, and its status survives
-- re-encounters: upserts refresh scrape data but never touch status; a
-- re-scraped shortlisted offer stays shortlisted.
CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY,
    company_slug TEXT NOT NULL,          -- slugify(company_name), the dedup identity half
    position_slug TEXT NOT NULL,        -- slugify(position_name), the dedup identity half
    job_id TEXT NOT NULL,               -- jobboard id of the first occurrence
    jobboard_name TEXT NOT NULL,        -- jobboard of the first occurrence
    position_name TEXT NOT NULL,
    company_name TEXT NOT NULL,
    published_at TEXT,                  -- ISO 8601, NULL when unknown
    renewed_at TEXT,                    -- ISO 8601, NULL when unknown
    technology_stack TEXT NOT NULL DEFAULT '[]',  -- JSON array of technologies
    description TEXT NOT NULL DEFAULT '',
    score INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'found'
        CHECK (status IN ('found', 'shortlisted', 'rejected')),
    first_seen_at REAL NOT NULL,        -- unix epoch seconds; never updated afterwards
    last_seen_at REAL NOT NULL,         -- unix epoch seconds; bumped on every upsert
    UNIQUE (company_slug, position_slug)
);

-- Every url an offer was encountered under, unique, first occurrence
-- first within a scrape (urls accumulate across runs via INSERT OR IGNORE).
CREATE TABLE IF NOT EXISTS offer_urls (
    offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    url TEXT NOT NULL,
    PRIMARY KEY (offer_id, url)
);
