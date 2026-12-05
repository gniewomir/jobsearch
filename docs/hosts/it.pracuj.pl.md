# it.pracuj.pl — scraping reconnaissance

Investigation date: **2026-12-04** (live probing with curl + curl_cffi + headless browser via CDP).

## How listings/jobs are rendered

- `it.pracuj.pl` (and `www.pracuj.pl`) are **Next.js apps behind Cloudflare**. The listing page is **server-side rendered** (job titles/companies are present in the raw HTML — verified: 353 KB HTML contains `"PHP / C# Developer"`), with client chunks served from `listing-it.gpcdn.pl` and hydration via React Server Components. So it is a hybrid SSR app, **not** a purely empty JS shell — but the HTML is useless to a plain HTTP client because of Cloudflare (below).
- **Plain curl on any HTML page → Cloudflare managed challenge**: `HTTP/2 403`, `cf-mitigated: challenge`, `server: cloudflare`, body is the "Just a moment..." challenge page (~6 KB). Same result with a full, realistic Chrome header set (Accept, sec-ch-ua, Sec-Fetch-*, Accept-Language, etc.) — the challenge is **TLS-fingerprint-based**, not header-based. `robots.txt` and `sitemap.xml`: robots.txt returns `200` to plain curl; `sitemap.xml` gets the 403 challenge, i.e. rules are path-scoped.
- **The real data plane is a JSON API gateway: `https://massachusetts.pracuj.pl`** (ASP.NET behind Cloudflare, sets `__cf_bm` cookie, sends `gp.route-template` response header). Discovered from the live page's network traffic:
  - `GET /jobOffers/listing/grouped?...` → **the full listing JSON** (200 to plain curl, no cookies/tokens needed)
  - `GET /jobOffers/listing/count?...` → `{"offersCount":11,"jobCenterOffersCount":0}`
  - `GET /jobOffers/listing/count/grouped?...&groupBy=itth&groupBy=wm&...` → facet counts
  - `GET /api/companies/metadata?ids=...` → employer metadata (200, open)
  - `GET /subservices/jobOffers/counts` → `{"main":74491,"it":6453,"blue":15354,"sales":16936,"engineering":13740}` (200, open)
  - `GET /offer/{offerId}/composed?languageCode=pl` → **full job offer JSON** — this one path IS Cloudflare-challenged for plain curl (consistent 403 `cf-mitigated: challenge`, even with Origin/Referer/browser headers), but returns 200 with **Chrome TLS impersonation (curl_cffi)** — no cookies or tokens required.
  - `https://alabama.pracuj.pl/forms/{offerId}/clauses` → application-form clauses (200, open; `[]` for this offer)
- Offer detail pages (`www.pracuj.pl/praca/...,oferta,{id}`) are Next.js SSR (`__NEXT_DATA__` ~31 KB, React Query `dehydratedState` with query key `["jobOffer","{id}","pl"]`); their runtimeConfig confirms `API_CLIENT_GATEWAY = https://massachusetts.pracuj.pl`.
- Note: it.pracuj.pl aggressively cross-promotes its sibling **justjoin.it** (Grupa Pracuj) — the listing page opened `justjoin.it/job-offers/krakow/javascript?published-date=7&remote=true` in a new tab during probing. Not a redirect (the it.pracuj.pl tab stayed put), but be aware the brand is being funneled toward justjoin.it.

## Pagination (advancing + end detection)

The listing API is page-number based:

- **`pn`** = page number (1-based), **`rop`** = rows (grouped offers) per page (site uses 50).
- Verified with `itth=33` (79 offers → 53 grouped): `pn=1&rop=50` → 53 groups? — page 1 held 50 groups, `pn=2` → 3 groups, next page empty. With `rop=2`: `pn=1` → 2 offers, `pn=2` → 2 offers, `pn=6` → 1 offer (11th of 11), `pn=7` → **empty**.
- Response shape: `{"groupedOffers":[...], "offersTotalCount":11, "groupedOffersTotalCount":11}`.
- **End detection (both work):**
  1. `groupedOffers` array is empty (too-high page still returns `200` + empty array, never an error).
  2. `len(groupedOffers) < rop` → last page.
  3. Precompute pages from `offersTotalCount` / `groupedOffersTotalCount` and `rop`.
- No cursor, no tokens — stateless page numbers.

## Filtering

The site's URL params map 1:1 to API query params (observed from the live page's own API calls for `it.pracuj.pl/praca/krakow;wp/ostatnich 7 dni;p,7?rd=30&wm=home-office,full-office,hybrid&itth=40`):

- `wp=Krak%C3%B3w` — workplace (city; also accepts region codes)
- `p=7` — publication period in days (facet keys observed: 1, 3, 7, 14, 30; "ostatnich 7 dni" = last 7 days)
- `itth=40` — IT technology filter ID on the it vertical: **40 = PHP** (page title "Praca PHP"), **33 = JavaScript** (title "Praca JavaScript", 79 hits). Other IDs visible in `groupBy=itth` facet (37→437 hits, 36→339, 268→211, 214→167, …). A page's itth→name mapping can be read from the rendered `<title>` ("Praca {tech}") or facet endpoint.
- `wm=home-office&wm=full-office&wm=hybrid` — work modes (repeatable param; also `mobile`)
- `rd=30` — radius in km around `wp`
- `pn`, `rop` — pagination (see above)
- `iwhpl=true`, `subservice=1` — subservice vertical selector; `subservice=1` = it.pracuj.pl (main=0; `/subservices/jobOffers/counts` shows the vertical IDs)
- Additional facet groups available via `count/grouped?groupBy=...`: `ws` (work schedule), `et` (employment type), `tc` (contract type), `ao` (?), `sef`, `df`, `ua`, `wpl`, `its` (IT specialization: backend/frontend/ai-ml/fullstack/…), `ap`, `hs`.

Example count call the site itself makes:
`GET https://massachusetts.pracuj.pl/jobOffers/listing/count?rd=30&wm=home-office&wm=full-office&wm=hybrid&itth=40&wp=Krak%C3%B3w&p=7&pn=1&rop=50&iwhpl=true&subservice=1`

## Extracting required data from a listing (position name, company name, offer URL)

All from `GET https://massachusetts.pracuj.pl/jobOffers/listing/grouped?{same params}` (plain curl, HTTP 200, `application/json`):

- Position name: `groupedOffers[].jobTitle`
- Company name: `groupedOffers[].companyName` (plus `companyId`, `companyProfileAbsoluteUri`)
- Offer URL: `groupedOffers[].offers[].offerAbsoluteUri` — canonical single-offer URL, e.g. `https://www.pracuj.pl/praca/php-c%23-developer-warszawa-prosta-68,oferta,1005250898` (offer id = the trailing number after `oferta,`; also in `offers[].partitionId`)
- Useful extras: `technologies[]` (**expected/required techs only** — see "Technology stack" below), `lastPublicated` / `initialPublicated` (ISO timestamps), `expirationDate`, `salaryDisplayText`, `workModes[]`, `positionLevels[]`, `typesOfContract[]`, `offers[].displayWorkplace`, `isRemoteWorkAllowed`, `aiSummary` (HTML), `aboutProjectShortDescription` and `jobDescription` (**truncated to ~246 chars in the listing — do not rely on them for full content**).

Note: one "grouped offer" can contain multiple `offers[]` (same job in several locations); iterate `offers[]` for distinct offer URLs.

## Extracting job offer content

Full offer JSON (needs TLS impersonation, see below):

`GET https://massachusetts.pracuj.pl/offer/{offerId}/composed?languageCode=pl` → ~15–20 KB JSON:

- `offer.attributes.jobTitle` — position name
- `offer.attributes.displayEmployerName` — company name
- `offer.attributes.offerAbsoluteUrl` — canonical offer URL
- **Full description**: `offer.textSections[]` — each `{sectionType, plainText, textElements[]}` with `sectionType` ∈ `about-project`, `responsibilities`, `requirements-expected`, `requirements-optional`, `offered`, `benefits`, `recruitment-stages`, `about-us-description`, `technologies-expected`, `technologies-optional`, `work-organization-work-style`. `plainText` is complete/untruncated (e.g. `about-project` = 347 chars here vs 246 truncated in the listing). Concatenate `plainText` of all sections for keyword whitelisting/categorization.
- Also: `offer.sections[]` (structured sections with titles for rendering), `offer.aiSummary` (HTML), `offer.attributes.description` (truncated), `offer.attributes.employment` (positionLevels/workModes/typesOfContract), `offer.attributes.workplaces[]`, `offer.attributes.applying.applyUrl`, `offer.publicationDetails.*` (dates, `isActive`), `offer.attributes.categories[]` / `leadingCategory` (e.g. "Administration of systems").

Alternative (worse): fetch the offer HTML page `https://www.pracuj.pl/praca/...,oferta,{id}` with curl_cffi (200, SSR'd) and parse the DOM or the embedded `__NEXT_DATA__` → `props.pageProps.dehydratedState.queries[].state.data` (same payload as the API). The API endpoint is cleaner.

## Assessing publication date

Publication dates are **absolute ISO 8601 UTC timestamps** and are available in **both** responses — no relative-only dates anywhere in the data plane, so no conversion is needed.

**Listing** (`jobOffers/listing/grouped` → `groupedOffers[]`, per grouped offer):

- `initialPublicated` — e.g. `"2026-11-18T13:24:06.527Z"` — **original posting date**
- `lastPublicated` — e.g. `"2026-12-03T13:24:06.527Z"` — **last publication/renewal date** (equals `initialPublicated` when never refreshed)
- `expirationDate` — e.g. `"2026-12-18T22:59:59Z"`

**Offer detail** (`/offer/{offerId}/composed` → `offer.publicationDetails`, same values):

- `dateOfInitialPublicationUtc` = listing's `initialPublicated`
- `lastPublishedUtc` = listing's `lastPublicated`
- `expirationDateUtc` / `expirationDateTimeUtc`, plus `isActive` (bool)

**Original vs renewal (important):** pracuj.pl lets employers re-publish/refresh offers, and the two fields diverge when that happens (verified: a RUBLON offer with `initialPublicated=2026-11-18` and `lastPublicated=2026-12-03`). The site's recency filter (`p=7`, "ostatnich 7 dni") and the rendered "Opublikowana : 3 grudnia 2026" label key on **`lastPublicated`** — so an old offer that was refreshed still shows up in "last 7 days". Use `initialPublicated` when you want the true first-posting date; use `lastPublicated` for "when did the recruiter last touch it". For dedup/freshness of a daily scrape, `lastPublicated` is the right recency signal.

**Renewal detection (`renewed_at`) — re-verified live 2026-12-04, listing only, no detail fetches needed:**

- Mapping: `renewed_at = lastPublicated` **iff** `lastPublicated != initialPublicated`, else `None` (equal ⇒ never refreshed, fresh post). `published_at = initialPublicated`.
- `lastPublicated != initialPublicated` reliably indicates a renewal: in a 12-offer PHP/Kraków sample, 11/12 had differing values (gaps of 3–15 days); the one fresh offer had identical values (`2026-12-04T09:35:34.123Z` on both fields).
- Listing values are **byte-identical** to the detail response's `publicationDetails.dateOfInitialPublicationUtc` / `lastPublishedUtc` for all 7 offers compared via curl_cffi — no drift, no timezone shift.
- The `p=7` filter was re-verified to key on `lastPublicated`: with `p=30` the sample had 12 offers; with `p=7` it had exactly the 11 whose `lastPublicated` ≥ 7 days back — including offers first posted 2026-11-09/11-13 (renewed in December) while excluding the one last touched 2026-11-20. Renewed old offers therefore **reappear** in recency windows.
- Renewals look like scheduled bumps, not edits: on every renewed offer the gap is an exact multiple of days and the **time-of-day (incl. the synthetic millisecond part) is preserved** exactly (e.g. `11-18T13:24:06.527Z` → `12-03T13:24:06.527Z`, 15 days). Day-level reliable; ignore sub-second precision.

**Reliability caveats:**

- Timestamps carry a millisecond part that looks synthetic (`.123Z` identical on both fields of one offer; `.88Z` on another) — treat the values as **day-level reliable**, don't trust sub-second precision.
- The dates are UTC ("Z"); the UI renders them as Polish day-level strings ("4 grudnia 2026") in local time, so near-midnight publications can differ by one calendar day between a naive UTC read and the site's display.
- `initialPublicated` is per grouped offer; all `offers[]` inside a group share it.

**Fallbacks (verified, if a response ever omits the fields):**

1. JSON-LD on the offer HTML page (fetch with curl_cffi): `<script type="application/ld+json">` contains a schema.org `JobPosting` with `datePosted` = `initialPublicated` value (e.g. `"datePosted":"2026-12-01T09:35:34.123Z"`) and `validThrough` = expiration — so JSON-LD gives the **original** date, not the renewal.
2. `GET https://massachusetts.pracuj.pl/OfferPage/SeoContent?offerId={id}&mode=split&languageCode=pl` (200, open to plain curl) — contains `title`/`description`/`breadcrumbs` but **no date**, so it is not useful for this.
3. The `p=1|3|7|14|30` filter can serve as a coarse recency proxy (bucket the offer into "published/refreshed within N days") if fields were ever missing — they currently are not.
4. Sitemap `lastmod` is not a fallback here: `sitemap.xml` is Cloudflare-challenged for plain HTTP clients.

## Technology stack (`technology_stack`)

**Live-verified 2026-12-04 on 7 offers (PHP filter) + 62 listing groups (PHP + JavaScript filters).**

**Listing (required techs only):**

- Path: `groupedOffers[].technologies[]` — flat string array, at the **group** level (shared by all `offers[]` in a group).
- Example: `["PHP", "C#", ".NET", ".NET Core", "SQL", "Git"]` (KUBO, offer 1005250898).
- Present and non-empty on all 62 groups probed (12 PHP/Kraków, 50 JavaScript/Kraków) — but it captures **only the "Expected" (wymagane) technologies**. Verified: for all 7 offers compared, listing `technologies[]` was exactly equal (same names, same order) to the detail response's expected-technology list.
- Free-form values appear too (the model is an "open dictionary"), e.g. `"OOP"`, `"Claude code"`, `"AI/LLM-powered services"`, `"shell scripting"` — expect non-canonical names and mixed casing (`"Git"` vs `"GIT"`, `"React"` vs `"React.js"`).

**Detail (where the optional techs live):**

- Required: `offer.textSections[]` → `sectionType == "technologies-expected"` → `textElements[]` (plain text variant: `plainText` = `"Expected, PHP, C#, ..."` — first token is the section title, use `textElements` instead).
- Optional: `offer.textSections[]` → `sectionType == "technologies-optional"` → `textElements[]`, e.g. `["Azure", "JavaScript", "Docker"]`. **The section is ABSENT when the employer provided no optional techs** (1 of 7 offers) — treat as empty, not as an error.
- Structured alternative (same data, richer model): `offer.sections[]` → `sectionType == "technologies"` → `subSections[]` → `subSections[].model.customItems[].name` for `technologies-expected` / `technologies-optional`. The `model` is `{"modelType": "open-dictionary", "dictionaryName": "ItTechnologies", "customItems": [...], "items": []}` — names may live in either `customItems` (free-form) or `items` (dictionary picks with `code`/`name`/icons; observed non-empty only in a third subsection type `technologies-os`, which carries operating systems: `Windows`/`macOS`/`Linux` — arguably out of scope for `technology_stack`).
- So the full required + optional stack is: `textElements` of `technologies-expected` + `technologies-optional` (dedupe if desired).

**Verdict:** the listing alone is **not sufficient** for the full stack — it gives the required subset only. To fill `technology_stack` with required + optional, a per-offer detail fetch (`/offer/{id}/composed` via curl_cffi impersonate='chrome') is required. If a listing-only pipeline is acceptable for a use case, `groupedOffers[].technologies[]` is a clean required-techs fallback. This mirrors the situation on theprotocol.it (listing = expected only; optional needs detail).

## Minimal effort approach (recommended recipe with example curl commands)

**Recipe: use the JSON API directly; you never need the HTML site.**

1. **List offers** (plain curl works — no cookies, no tokens, no JS):

```bash
curl "https://massachusetts.pracuj.pl/jobOffers/listing/grouped?rd=30&wm=home-office&wm=full-office&wm=hybrid&itth=40&wp=Krak%C3%B3w&p=7&pn=1&rop=50&iwhpl=true&subservice=1" \
  -A "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
# → {"groupedOffers":[{ "jobTitle":"PHP / C# Developer", "companyName":"KUBO",
#      "offers":[{"partitionId":1005250898, "offerAbsoluteUri":"https://www.pracuj.pl/praca/...,oferta,1005250898"}], ...}],
#    "offersTotalCount":11, "groupedOffersTotalCount":11}
```

2. **Advance**: loop `pn=1,2,...` until `groupedOffers == []` (or `len < rop`, or `pn > ceil(groupedOffersTotalCount/rop)`).

3. **Fetch full offer content** — `/offer/*` is Cloudflare-fingerprint-gated, so use `curl_cffi` (Chrome TLS impersonation), **not** plain curl/requests:

```bash
pip install curl_cffi
python - <<'EOF'
from curl_cffi import requests as cr
r = cr.get("https://massachusetts.pracuj.pl/offer/1005250898/composed?languageCode=pl",
           impersonate="chrome", timeout=30)
o = r.json()["offer"]
print(o["attributes"]["jobTitle"], "|", o["attributes"]["displayEmployerName"])
print(o["attributes"]["offerAbsoluteUrl"])
text = "\n".join(t["plainText"] for t in o["textSections"])   # full description
techs = [t for sec in o["textSections"]
         if sec["sectionType"] in ("technologies-expected", "technologies-optional")
         for t in sec.get("textElements", [])]                # required + optional stack
EOF
```

4. Use one shared HTTP session (cookies are not required; `__cf_bm` is set automatically and can be ignored). Keep a sane delay (e.g. 1–2 s between detail fetches) as a courtesy — 25 rapid listing requests returned all 200 with no 429, but behavior under sustained load is unverified.

Tip: `curl_cffi`'s `impersonate="chrome"` also fetches the listing/HTML pages fine, so you can use it uniformly for everything; plain curl suffices for everything except `/offer/{id}/composed`.

## Anti-bot / effort notes

- **Cloudflare in front of everything** (`server: cloudflare`, `cf-ray` served from WAW edge, `__cf_bm` bot-management cookie).
- **HTML pages (`it.pracuj.pl`, `www.pracuj.pl`)**: plain curl/requests → `403` + `cf-mitigated: challenge` ("Just a moment..."). Full browser headers don't help; it's TLS/JA3 fingerprinting. curl_cffi with `impersonate="chrome"` returns `200` with full SSR content, so **a headless browser is NOT needed**; stealth beyond TLS impersonation is not needed.
- **API gateway `massachusetts.pracuj.pl`**: listing/count/facet/metadata endpoints are **open to plain curl** (200 JSON, no cookies/tokens, no challenge). Only the detail endpoint **`/offer/{id}/composed`** is fingerprint-gated (consistent 403 challenge for curl/Python-requests even with browser headers incl. Origin/Referer); curl_cffi Chrome impersonation passes it statelessly (verified on multiple offers).
- **No rate limiting observed**: 25 back-to-back listing requests → all 200, no 429, no challenge escalation, no `Retry-After` headers. Unverified under heavy sustained load; no evidence of IP blocking from a residential IP.
- **No auth/tokens anywhere** for public listing/offer data. No API key, no GraphQL, no session cookies needed.
- `robots.txt` (served 200 to curl) is Cloudflare-managed "content signals": `search=yes, ai-train=no, use=reference`, with `Disallow: /` for GPTBot, CCBot, ClaudeBot, anthropic-ai, etc. — factor this into your scraping policy/compliance decisions.
- The justjoin.it takeover popup on it.pracuj.pl is a UI nuisance only; scraping via the API never touches it. Grupa Pracuj appears to be funneling it.pracuj.pl traffic to justjoin.it, so expect the it.pracuj.pl frontend to eventually be retired — the massachusetts API is the stable interface to pracuj.pl offer data.
