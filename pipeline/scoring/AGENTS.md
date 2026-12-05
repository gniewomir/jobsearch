Scoring package exposes the offer score calculator

It takes a generator of DeduplicatedJobOffers and lazily yields every one of them
highest score first; each yielded offer carries its computed score in the `score` field

Score is the sum of keyword-config line matches: +1 per green.txt line matching the
offer, -1 per red.txt line (a line counts once regardless of how many of its values appear)

Matching follows config/AGENTS.md syntax and semantics (parsed by pipeline/filter):
case-insensitive whole-word values, '|' = OR within a line, ';' = AND within a line

Scanned text scope: position name, company name and every technology in the stack

No offer is dropped and scores can be zero or negative; ties keep input order (stable sort)
