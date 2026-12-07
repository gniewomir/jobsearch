# app/tui

* full-screen Textual review UI over offers stored in data/jobsearch.db
* pure consumer of app/db (ADR 0003) — imports nothing from app/cli
* layering: `state.py` holds all browse logic and repository calls and must stay Textual-free; `main.py` maps keybindings to BrowseState and re-renders only
* single screen: census header, scrollable offer detail (markdown), keybinding footer
* filter cycle: found → shortlisted → applied → rejected → all; status change advances to the next offer under the active filter
* `n` skips to the next offer under the active filter (wraps) without touching its status; `p` steps back to the previous one (wraps)
* `u` undoes the most recent status change (one press per change, most recent first; history capped in `BrowseState`) — navigation actions record nothing
