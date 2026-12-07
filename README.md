# jobsearch

Scrapes IT job offers from Polish job boards (theprotocol.it, justjoin.it, it.pracuj.pl, nofluffjobs.com, czyjesteldorado.pl, solid.jobs, bulldogjob.pl), filters them against keyword rules, deduplicates, and stores them in a SQLite database. Offers get scored based on keywords and recency so they can be veted fast in terminal - without navigating UI of 7 different websites.  

## Example

Configuration for a senior focusing on TypeScript ecosystem with PHP and Python in the crayon box, but no meaningful Java experience and deep hatred for Django on top. 

config/queries.yaml

```yaml
depth_days: 30
city: Kraków
technologies:
  - JavaScript
  - TypeScript
seniority:
  - senior
```

config/blacklist_title.txt

```
# blacklist frontend roles
"Frontend"|"Front End"|"Front-End"
```

config/blacklist_tech.txt

```
# blacklist java ecosystem
Java|Kotlin|Scala|"Spring Boot"|Spring|Maven|JUnit|Eclipse
```

config/vote_up.txt

```
# any of 
Nest.js|NestJS|"Nest JS"
# all of
PHP;Symfony
# just one
PHP
Python
```

config/vote_down.txt

```
# to much magic 
Django
```

Result: 
![TUI](docs/screenshots/tui.png)

## How to run

Requires Python >= 3.14 and uv.

```bash
# copy example config and adjust to your liking
cp -n config/example/* config/

# scrape offers from the configured period, then review them in the TUI
./run.sh

# scrape only
./run.sh pipeline

# shortlist, apply or reject found ofers in terminal based ui
./run.sh tui
```

## Storage

HTTP responses are cached in `data/jobsearch.db` (SQLite, gitignored) so
repeat runs don't re-fetch unchanged pages. The database is created and
migrated automatically on first use. To wipe the cache:

```bash
./run.sh cache-clear
```

## How to configure

All configuration lives in `config/`.

### `queries.yaml`

Canonical, board-agnostic search definition (ADR 0002). Each board
module generates its own API queries from these fields:

* `depth_days` — search depth in days (default 7)
* `city` — city display name (e.g. `Kraków`)
* `technologies` — list of technology names
* `seniority` — list of `junior | mid | senior | lead | manager | head | executive`

Two queries are generated per technology: one scoped to the city, one
scoped to remote roles. A technology a board cannot express is skipped
for that board with a warning. See `config/AGENTS.md` for the full
schema and seniority fold rules.

### Keyword files

Syntax shared by all keyword files (`#` comments and blank lines ignored):

* `|` separates values with OR relation, `;` with AND — never both on one line
* values containing whitespace must be wrapped in double quotes
* values match as whole words (not substrings), case-insensitively
* a malformed file is a fatal error (the run fails with `file:line` context)

| File                    | Effect                                                                       |
| ----------------------- | ---------------------------------------------------------------------------- |
| `blacklist_title.txt`   | skips offers where title contains blacklisted entry                          |
| `blacklist_company.txt` | skips offers where company contains blacklisted entry                        |
| `blacklist_tech.txt`    | skips offers where title, company or any tech contains blacklisted entry     |
| `whitelist.txt`         | skips offers unless title, company or any tech contains an whitelisted entry |
| `vote_up.txt`           | each matching line adds +1 to the offer's score                              |
| `vote_down.txt`         | each matching line adds -1 to the offer's score                              |

Blacklists and whitelist apply twice. Fresh offers must pass them at scrape
time, and after every run the pipeline re-checks every stored offer — the
verdict is stored as a `passes_filters` flag, exactly how scores are
recomputed. The TUI hides non-passing offers from the unvetted `found` view
and census, so editing the files also cleans up offers stored by earlier
runs. Curated statuses (`shortlisted`, `applied`, `rejected`) are your
explicit decisions and are never keyword-hidden — non-passing offers stay
visible under `all`, marked as failing the current filters. Seniority is
not re-checked (it is resolved per board at scrape time and not stored).
