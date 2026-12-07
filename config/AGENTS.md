# Description correct configuration syntax and intended meaning - not behaviour of consumers 

## *.dist
* configuration examples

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

## queries.yaml
* canonical, board-agnostic search definition (ADR 0002)
* keys (all required except depth_days which defaults to 7):
  * `depth_days` — positive integer; search depth in days
  * `city` — non-empty string; canonical city display name (e.g. `Kraków`)
  * `technologies` — non-empty list of technology name strings
  * `seniority` — non-empty list; each entry must be one of
    `junior | mid | senior | lead | manager | head | executive`
* unknown keys, wrong types, empty lists, or unknown seniority values
  are a fatal error
* the file exposes zero board-specific information — value mappings
  live in board modules
