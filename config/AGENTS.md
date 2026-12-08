# Correct configuration syntax and intended meaning - not behaviour of consumers 

## Missing vs malformed (ADR 0006)
* a missing config file is created by copying the corresponding template from
  config/example/ (idempotent; existing files are never touched) and a warning
  is emitted — ingestion goes through app.config.ensure_config()
* a malformed config file is a fatal error

## blacklist.txt, vote_up.txt, vote_down.txt 
* lines starting with # are comments and should be ignored 
* empty lines should be ignored 
* multiple values with OR relation will be separated by |
* multiple values with AND relation will be separated by ;
* line cannot contain both | and ;
* values containing whitespace should be wrapped in double quotes
* a value matches when it appears as a whole word (whitespace/punctuation-delimited), not as a substring of a larger word
* all specified values will be looked for in a case insensitive manner
* if file does not adhere to these rules it is a fatal error 

## blacklist_*.txt
* list of keywords that will skip job from output per context if present

## whitelist.txt
* list of keywords that will skip job from output per context if missing

## vote_up.txt
* list of keywords that will award job with higher score - sorting it higher

## vote_down.txt
* list of keywords that will award job with lower score - sorting it lower

## config.yaml
* canonical, board-agnostic search definition (ADR 0002) plus two optional
  infrastructure paths (ADR 0007)
* search criterion keys (all optional; an absent key means "unrestricted" for
  that dimension):
  * `depth_days` — positive integer; search depth in days; default 7
  * `city` — non-empty string; canonical city display name (e.g. `Kraków`)
  * `technologies` — non-empty list of technology name strings
  * `seniority` — non-empty list; each entry must be one of
    `junior | mid | senior | lead | manager | head | executive`
* infrastructure path keys (optional; an absent key means the package default
  applied by app/db — NOT "unrestricted"; both must be non-empty path strings
  when present):
  * `database_path` — sqlite database file; default `data/jobsearch.db`;
    relative paths resolve against the project root; parent directories are
    created on demand; a value naming an existing directory is fatal
  * `migrations_dir` — directory holding the forward-only migrations;
    default `app/db/migrations`; must be an existing directory when set
* unknown keys, wrong types, empty lists, or unknown seniority values
  are a fatal error — "unrestricted" is expressed by absence, not by an empty list
* when `city` is present, two queries are generated per technology × seniority
  (city-scoped + remote); when `city` is absent, one all-locations query per
  technology is generated instead
* when `technologies` is absent, a single query without the technology facet is
  generated; when `seniority` is absent, the seniority facet and the post-scrape
  seniority filter are both omitted
* the file exposes zero board-specific information — value mappings
  live in board modules
