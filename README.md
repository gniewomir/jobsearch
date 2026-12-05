# jobsearch

Scrapes IT job offers published on a given day from Polish job boards
(theprotocol.it, justjoin.it, it.pracuj.pl, nofluffjobs.com, czyjesteldorado.pl,
solid.jobs, bulldogjob.pl), filters them against keyword rules, deduplicates,
scores, and writes the results to `data/<YYYY-MM-DD>.txt` (best score first).

## How to run

Requires Python >= 3.14.

```bash
# install dependencies (curl-cffi, typer)
uv sync            # or: pip install curl-cffi>=0.17.0 typer

# scrape today's offers (Europe/Warsaw)
./run.sh pipeline             # or: uv run jobsearch pipeline

# scrape a specific day
./run.sh pipeline 2026-12-04  # or: uv run jobsearch pipeline 2026-12-04
```

Only offers whose publication/renewal date falls within the target day are
kept. The output file `data/<YYYY-MM-DD>.txt` is overwritten on every run.

## Storage

HTTP responses are cached in `data/jobsearch.db` (SQLite, gitignored) so
repeat runs don't re-fetch unchanged pages. The database is created and
migrated automatically on first use. To wipe the cache:

```bash
./run.sh cache-clear
```

## How to configure

All configuration lives in `config/`.

### `search.txt`

Search URLs to scrape — one per line (`#` comments and blank lines ignored).
A board with no URLs for its host simply yields no offers.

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
| `green.txt`             | each matching line adds +1 to the offer's score                              |
| `red.txt`               | each matching line adds -1 to the offer's score                              |

## Output

`data/<YYYY-MM-DD>.txt` — one block per accepted, deduplicated offer
(company + position, URLs, tech stack, score), sorted highest score first.
