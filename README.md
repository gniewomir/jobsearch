# jobsearch

Scrapes IT job offers from Polish job boards (theprotocol.it, justjoin.it, it.pracuj.pl, nofluffjobs.com, czyjesteldorado.pl, solid.jobs, bulldogjob.pl), filters them against keyword rules, and streams each accepted offer into a SQLite database (dedup is the DB upsert on slugified company + position). Offers get scored based on keywords and recency so they can be veted fast in terminal - without navigating UI of 7 different websites.  

## Example

Configuration for a senior focusing on TypeScript ecosystem with PHP and Python in the crayon box, but no meaningful Java experience and deep hatred for Django on top. 

If you see something that is a poor fit or number of matching offers is overwhelming just refine blacklist further and re-run tool. New filtering rules will be applied to all not-yet-classified offers.

config/config.yaml

```yaml
depth_days: 30
city: Kraków
technologies:
  - JavaScript
  - TypeScript
seniority:
  - senior
```

config/blacklist_company.txt

```
# high employee rotation
Weyland-Yutani
```

config/blacklist_title.txt

```
# blacklist frontend roles in job title
"Frontend"|"Front End"|"Front-End"
```

config/blacklist_tech.txt

```
# blacklist java ecosystem in extracted tech stack
Java|Kotlin|Scala|"Spring Boot"|Spring|Maven|JUnit|Eclipse
```

config/vote_up.txt

```
# lookup in all text data for a job offer
#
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
# lookup in all text data for a job offer
#
# to much magic 
Django
```

Result: 
![TUI](docs/screenshots/tui.gif)

## How to run

Requires Python >= 3.14 and uv.

```bash
# copy example config and adjust it to your liking
cp -n config/example/* config/

# scrape offers from the configured period, then review them in the TUI
./run.sh

# scrape only
./run.sh pipeline

# shortlist, apply or reject found ofers in terminal based ui
./run.sh tui

# serve stored offers to MCP clients (registered project-locally for Cursor in .cursor/mcp.json)
./run.sh mcp

# clear http responses cache
./run.sh cache-clear
```

## MCP server

`./run.sh mcp` serves stored offers to MCP clients. It is registered project-locally in `.cursor/mcp.json`.

Cursor treats project-scope MCP servers as untrusted — the config ships with the repo and can specify an arbitrary shell command, so it is never auto-enabled. Enable it once via **Customize → MCPs**; the approval is remembered per project.

## How to configure

All configuration lives in `config/`.

### `config.yaml`

Canonical, board-agnostic search definition (ADR 0002). Each board
module generates its own API queries from these fields:

* `depth_days` — search depth in days (default 7)
* `city` — city display name (e.g. `Kraków`); omit to search every location
* `technologies` — list of technology names; omit to search every technology
* `seniority` — list of `junior | mid | senior | lead | manager | head | executive`; omit to accept every level

Every criterion key is optional — an omitted key means "unrestricted"
for that dimension. When a city is configured, two queries are
generated per technology: one scoped to the city, one scoped to
remote roles. A technology a board cannot express is skipped for that
board with a warning. See `config/AGENTS.md` for the full schema and
seniority fold rules.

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
