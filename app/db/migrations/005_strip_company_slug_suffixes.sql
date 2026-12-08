-- Data migration: recompute company_slug for stored offers under the
-- suffix-stripping rule the pipeline applies to new rows (app/cli/
-- main.py: _COMPANY_SLUG_SUFFIXES + company_slug).
--
-- Rows ingested before that rule stored slugify(company_name) verbatim,
-- so one company spelled "Foo Sp. z o.o." by one board and "Foo S.A."
-- by another occupies two rows ("foo-sp-z-o-o", "foo-s-a") where the
-- pipeline now upserts one ("foo"). Until this runs, the next scrape
-- would insert a THIRD row (the stripped identity) instead of
-- refreshing either stored one.
--
-- The rule is transcribed, not shared: app/db imports nothing from its
-- consumers (ADR 0003), so the suffix list below is a frozen copy of
-- _COMPANY_SLUG_SUFFIXES as of this file. Migrations are snapshots —
-- a later suffix-list edit needs its own migration.
--
-- ONE strip pass: the longest matching suffix is removed, once. The
-- Python rule loops until stable, but the common compounds are already
-- atomic list entries ("-sp-z-o-o-sp-k", the full "spolka-..." chain),
-- so same-kind stacks are covered in one pass. Only mixed stacks
-- across different legal forms keep a residual suffix ("Foo S.A.
-- Sp. z o.o." -> "foo-s-a-sp-z-o-o" -> "foo-s-a"). Accepted: such a
-- row never matches a future fully-stripped encounter, so the next
-- scrape of that company starts a fresh row and this one stays as
-- history.
--
-- The `slug != suffix` guard from the Python is omitted: slugify
-- never leaves a leading hyphen, so a slug can never equal a suffix
-- (and every pattern below carries the suffix's leading hyphen, so a
-- slug shorter than the suffix cannot match either).
--
-- Stripping merges rows onto one (company_slug, position_slug)
-- identity — the UNIQUE upsert key — so each collision group keeps one
-- survivor under the upsert's own policy (offers.py):
--   1. a curated status (shortlisted/applied/rejected) — user
--      decisions outrank scrape data
--   2. else the most recent encounter (most-recent-encounter-wins)
--   3. else the lowest id (deterministic)
-- Losers' urls are re-parented to the survivor (INSERT OR IGNORE, the
-- same accumulation rule the upsert uses) before the losers are
-- deleted — the offer_urls FK is ON DELETE CASCADE, so deleting first
-- would destroy them. Seen-at timestamps merge to the group's MIN/MAX,
-- what one identity's upsert history would look like. score and
-- passes_filters are untouched: both derive from text columns, not
-- slugs, and the pipeline recomputes them for every stored offer after
-- each run anyway (ADR 0005).

-- 1. id -> stripped slug. Longest suffix first, mirroring the tuple's
--    ordering: a shorter suffix must not eat a longer one's leftovers
--    ("-sp-z-o-o" must not hide "-sp-z-o-o-sp-k").
CREATE TABLE company_slug_fix (
    id       INTEGER PRIMARY KEY,
    new_slug TEXT NOT NULL
);

INSERT INTO company_slug_fix
SELECT id,
       CASE
           WHEN substr(company_slug, -length('-spolka-z-ograniczona-odpowiedzialnoscia-spolka-komandytowa'))
                   = '-spolka-z-ograniczona-odpowiedzialnoscia-spolka-komandytowa'
               THEN substr(company_slug, 1, length(company_slug)
                   - length('-spolka-z-ograniczona-odpowiedzialnoscia-spolka-komandytowa'))
           WHEN substr(company_slug, -length('-spolka-z-ograniczona-odpowiedzialnoscia'))
                   = '-spolka-z-ograniczona-odpowiedzialnoscia'
               THEN substr(company_slug, 1, length(company_slug)
                   - length('-spolka-z-ograniczona-odpowiedzialnoscia'))
           WHEN substr(company_slug, -length('-spolka-komandytowa')) = '-spolka-komandytowa'
               THEN substr(company_slug, 1, length(company_slug) - length('-spolka-komandytowa'))
           WHEN substr(company_slug, -length('-spolka-akcyjna')) = '-spolka-akcyjna'
               THEN substr(company_slug, 1, length(company_slug) - length('-spolka-akcyjna'))
           WHEN substr(company_slug, -length('-sp-z-o-o-sp-k')) = '-sp-z-o-o-sp-k'
               THEN substr(company_slug, 1, length(company_slug) - length('-sp-z-o-o-sp-k'))
           WHEN substr(company_slug, -length('-sp-z-o-o')) = '-sp-z-o-o'
               THEN substr(company_slug, 1, length(company_slug) - length('-sp-z-o-o'))
           WHEN substr(company_slug, -length('-sp-k')) = '-sp-k'
               THEN substr(company_slug, 1, length(company_slug) - length('-sp-k'))
           WHEN substr(company_slug, -length('-s-k-a')) = '-s-k-a'
               THEN substr(company_slug, 1, length(company_slug) - length('-s-k-a'))
           WHEN substr(company_slug, -length('-s-a')) = '-s-a'
               THEN substr(company_slug, 1, length(company_slug) - length('-s-a'))
           ELSE company_slug
       END
FROM offers;

-- 2. Collision groups: rows collapsing onto one (new_slug,
--    position_slug) identity, with the survivor.
CREATE TABLE company_slug_collisions (
    new_slug      TEXT NOT NULL,
    position_slug TEXT NOT NULL,
    survivor_id   INTEGER NOT NULL,
    PRIMARY KEY (new_slug, position_slug)
);

INSERT INTO company_slug_collisions (new_slug, position_slug, survivor_id)
SELECT new_slug, position_slug, survivor_id
FROM (
    SELECT f.new_slug,
           o.position_slug,
           f.id AS survivor_id,
           COUNT(*) OVER (PARTITION BY f.new_slug, o.position_slug) AS group_size,
           ROW_NUMBER() OVER (
               PARTITION BY f.new_slug, o.position_slug
               ORDER BY (o.status <> 'found') DESC,   -- curated outranks scrape data
                        o.last_seen_at DESC,          -- else most recent encounter
                        o.id ASC                      -- else deterministic
           ) AS rank_in_group
    FROM company_slug_fix f
    JOIN offers o ON o.id = f.id
)
WHERE group_size > 1 AND rank_in_group = 1;

-- 3. Re-parent every loser's urls to its survivor BEFORE any delete
--    (the delete below cascades through offer_urls). OR IGNORE skips
--    urls the survivor already owns — the same accumulation rule the
--    upsert uses, e.g. one board changed its company spelling between
--    scrapes, so both identities captured the same posting url.
INSERT OR IGNORE INTO offer_urls (offer_id, url)
SELECT c.survivor_id, u.url
FROM company_slug_collisions c
JOIN company_slug_fix f ON f.new_slug = c.new_slug
JOIN offers o ON o.id = f.id
             AND o.position_slug = c.position_slug
             AND o.id <> c.survivor_id
JOIN offer_urls u ON u.offer_id = o.id;

-- 4. Seen-at timestamps span the whole group — what one identity's
--    upsert history would look like (first_seen_at is set once and
--    last_seen_at bumped per encounter).
UPDATE offers
SET first_seen_at = (SELECT MIN(o2.first_seen_at)
                     FROM offers o2
                     JOIN company_slug_fix f2 ON f2.id = o2.id
                     JOIN company_slug_fix fs ON fs.id = offers.id
                     WHERE f2.new_slug = fs.new_slug
                       AND o2.position_slug = offers.position_slug),
    last_seen_at  = (SELECT MAX(o2.last_seen_at)
                     FROM offers o2
                     JOIN company_slug_fix f2 ON f2.id = o2.id
                     JOIN company_slug_fix fs ON fs.id = offers.id
                     WHERE f2.new_slug = fs.new_slug
                       AND o2.position_slug = offers.position_slug)
WHERE id IN (SELECT survivor_id FROM company_slug_collisions);

-- 5. Delete the losers (their urls already live on the survivor;
--    nothing else references offers).
DELETE FROM offers
WHERE id IN (
    SELECT o.id
    FROM company_slug_collisions c
    JOIN company_slug_fix f ON f.new_slug = c.new_slug
    JOIN offers o ON o.id = f.id
                 AND o.position_slug = c.position_slug
                 AND o.id <> c.survivor_id
);

-- 6. Apply the new slugs. Safe only NOW: UNIQUE (company_slug,
--    position_slug) is enforced row-by-row mid-statement, so renaming
--    in place before step 5 would abort on the first collision
--    (survivor "foo-sp-z-o-o" -> "foo" while old "foo" still exists).
UPDATE offers
SET company_slug = (SELECT new_slug
                    FROM company_slug_fix f
                    WHERE f.id = offers.id);

-- 7. Drop the scaffolding.
DROP TABLE company_slug_collisions;
DROP TABLE company_slug_fix;
