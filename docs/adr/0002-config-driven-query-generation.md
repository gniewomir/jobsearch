# ADR 0002: Config-driven query generation — canonical search config, no hand-crafted URLs

## Decisions

- search criteria are expressed as YAML config 
- config vocabulary is job board agnostic and translated to per board specifics 

## Why

- pasting listing urls was good starting point, but proven fragile and error-prone
