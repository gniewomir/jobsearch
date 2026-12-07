Scoring package exposes the offer score calculator

It takes a generator of DeduplicatedJobOffers and lazily yields every one of them
highest score first; each yielded offer carries its computed score in the `score` field

Score is the sum of keyword-config line matches: +1 per vote_up.txt line matching the
offer, -1 per vote_down.txt line (a line counts once regardless of how many of its values appear)

No offer is dropped and scores can be zero or negative; ties keep input order (stable sort)
