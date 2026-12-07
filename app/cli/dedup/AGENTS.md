Dedup package exposes the offer deduplicator

It takes a list of JobOffers and lazily yields one DeduplicatedJobOffer per duplicate set:
properties come from the first occurrence (input order), `urls` collects every
encountered duplicate's url (first occurrence first), storing each url only once

Two offers are duplicates when their trimmed and slugified company names AND
trimmed and slugified position names match; slugify transliterates Polish
diacritics, case-folds and collapses non-alphanumeric runs to a single hyphen

Offers without duplicates are yielded as single-element sets; result order
follows first occurrence