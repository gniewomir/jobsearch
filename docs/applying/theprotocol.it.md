# theprotocol.it — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl + a real Chromium browser to pass the site's Cloudflare challenge; 82 listing `POST /offers/_search` pages, 52 offer-detail fetches (paced ≥2 s), ~20 public JS chunks pulled from `tahirihhira.gpcdn.pl`, one offer page + inline apply form opened in the browser, 12 external apply URLs followed, `auth.theprotocol.it` probed). API mechanics cross-reference: [docs/scraping/theprotocol.it.md](../scraping/theprotocol.it.md) (apus-api base, antiforgery pair, listing/detail schema, CF 1010 risk). **No application was submitted and no account was created** — Case A is documented from the live form UI, the client JS bundles (live-fetched), and safe endpoint probes (GET/OPTIONS; one cookie-less empty POST that hit the antiforgery 401 wall before any validation could run).

There are exactly three apply modes, driven by `attributes.applying.applyingType` in the offer detail: `"strefa"` = **Case A** (board-hosted form), `"ats"` and `"erecruiter"` = **Case B** (external redirect, two integration flavors).

## How applying is initiated (offer-level apply data)

- **Listing level (`POST /offers/_search`)**: no apply fields at all in `offers[]` (same key set as the scraping doc) — **except `badges.isQuickApply` (bool)**, which is a perfect Case A/B proxy: live-verified `isQuickApply == true ⇔ applyingType == "strefa"` on a 32-offer random sample, 0 mismatches. This is the only listing-level discriminator.
- **Detail level (`GET /offers/{id}`)**: `attributes.applying` object (live-verified on 52 offers):
  - `applyingType` — `"strefa"` / `"ats"` / `"erecruiter"` (only these three values observed; 22 strefa / 23 ats / 7 erecruiter in the sample).
  - `applyFormUrlSegment` — for `strefa`: relative `aplikuj/{offerUrlName}` (a canonical-but-redirecting URL, see below); for `ats`/`erecruiter`: the **absolute external apply URL** (traffit, erecruiter, company site, …), with source attribution params (`?source=pracuj.pl`, `utm_source=pracuj` — offers are syndicated from Grupa Pracuj's pracuj.pl).
  - `referenceNumber`, `contactPhone` (always null in sample), `processingOfPersonalDataClause` (`shortText`/`longText` — per-employer GDPR clause), `strefa.futureRecruitmentAgreement` (consent text or null; null ⇒ no consent checkbox).
  - Top-level detail flag `hasExternalEmailForNotification` (bool): `true` on all 12 sampled external offers, `false` on all strefa offers — board offers e-mail status notification for external applications (exact trigger inferred).
- **UI entry points (live-verified in browser)**:
  - `strefa` offer page (`/szczegoly/praca/{offerUrlName}`): "quick apply" button (appears 4×, incl. sticky sidebar) **expands the form inline** — no navigation. The canonical `https://theprotocol.it/aplikuj/{offerUrlName}` URL **redirects to the homepage when opened directly** (verified twice in browser) — do not treat `applyFormUrlSegment` as a usable URL for strefa; it is data, not an entry point.
  - `ats`/`erecruiter` offer page: clicking Aplikuj calls `getExternalApplyUrl(applyFormUrlSegment, applyingType, offerUrlName)` then `window.open(url, "_blank")` (bundle-verified); for `ats` the board additionally shows its own THANKYOU_APPLY_ATS view.
  - `erecruiter` special handling (bundle-verified): the board appends `thankYouPageUrl` (encodeURIComponent of a board thank-you page) to the e-recruiter URL, and **if the candidate is logged in**, fetches `GET /offers/api/users/me/profile/accessToken` and appends it — i.e. e-recruiter forms can be prefilled from the board profile. Deeper integration than plain `ats`.

## Case A — board-hosted CV submission (`applyingType: "strefa"`)

### Entry point
"quick apply" on the offer page → inline form (anonymous, **no login wall — live-verified in browser without any account**). Form loads via lazy chunks `81730/90563/66150/94610/98926/53357` from `tahirihhira.gpcdn.pl` (CDN, curl-accessible — the main domain itself stays Cloudflare-challenged for curl).

### Form fields (live-verified UI + bundle)
First name*, Last name*, E-mail*, Phone (optional, format-validated), **CV upload: PDF only, max 5 MB** (`accept="application/pdf"`, label "PDF, max size 5 MB"; server 413 → "Za duży rozmiar pliku. Maks. 5 MB" per client error handler) **or** CV-as-link ("add link" → repeatable `{url, type}` list), optional consent checkbox (`futureRecruitmentAgreement` — present only when the offer carries consent text), optional "Create a free account to track your application status" checkbox. **No cover-letter field.**

### Submit endpoint (bundle-verified from live-fetched chunks `13245`, `53357`)
Two branches by auth state:

| branch | request |
|---|---|
| anonymous (no account) | `POST https://apus-api.theprotocol.it/applications` — base URL is `NEXT_PUBLIC_GATEWAY` from `__NEXT_DATA__` (live-verified = `https://apus-api.theprotocol.it`), so it **bypasses the main domain's Cloudflare**; multipart FormData, axios timeout 60 s |
| logged-in | `POST https://theprotocol.it/offers/api/applications/send` — same-origin proxy path on the Cloudflare-challenged main domain |

Headers (both branches): `x-recaptcha-token: <reCAPTCHA v3 token, action "application_form", site key 6LcyPVoaAAAAAGE06bxGXStC4zZeBaAdS2LWUOyQ>`, `x-recaptcha-version: 3`, the antiforgery pair (cookie `_stemantiforgery` + `X-XSRF-TOKEN` header from the `XSRF-TOKEN` cookie, axios `withXSRFToken: true` — bootstrap via `GET /csrf-token`, same as `_search`; **live-verified: POST without cookies → 401**), `X-Application-Name: theprotocol-offers`, `X-Application-Version: 4.4.1506`, `withCredentials: true`.

**Multipart parts** (exact, from the bundle's FormData builder):

| part | always? | notes |
|---|---|---|
| `offerId` | yes | offer UUID |
| `name` / `lastName` / `email` | yes | strings |
| `phoneNumber` | if set | optional |
| `cv` | if file chosen | the actual PDF file part |
| `cvId` | if stored CV used | file id from candidate profile (authenticated prefill) |
| `attributes` | if links added | JSON string, e.g. `{"links":[{"url":"…","type":"…"}]}` |
| `FutureRecruitmentAgreement` | yes | literal `"true"` / `"false"` |

Response contains `applicationId` (bundle callback). On **403** the client shows a reCAPTCHA **v2 checkbox** fallback ("Musimy upewnić się, że nie jesteś robotem", key `6Lf8KD8eAAAAAHCg2mk6xR3Y5EVVO4Iosx7yPXdQ`) and retries with `x-recaptcha-version: 2` + fresh token — i.e. **server-side reCAPTCHA enforcement is designed-in** (enforcement strength inferred; POST with payload never exercised, per hard rule). Validation errors come back as a JSON array mapped onto form fields.

**Endpoint probes (live-verified, non-submitting):** `GET /applications` → 404 (POST-only route); `OPTIONS /applications` → 204, `access-control-allow-methods: *,POST,DELETE,PUT,OPTIONS`, `access-control-allow-origin: https://theprotocol.it`, `access-control-allow-credentials: true`; empty POST without cookies → `401` (antiforgery wall, identical to `_search`).

### Auth requirements & candidate profile
- **Applying needs no account.** Optional post-apply registration: `POST /offers/api/accounts/multi-step` (bundle; authenticated-path account creation) and the standalone auth app `https://auth.theprotocol.it` (Next.js, own title "Zarejestruj się - theprotocol.it", `/` → 307 `/register`; Grupa Pracuj family SSO). Not probed further (no account creation per hard rule).
- **Stored profile enables near-1-click:** `GET /users/me?fields=ContactData,…` (401 anonymous — live-verified) returns `contactData` with firstName/lastName/email/phone, `file {fileId, name}` (stored CV) and `links` — the form prefills from it and submits `cvId` instead of a re-upload. Stored-CV download: `GET /offers/api/users/data/cv`. Applied-offer tracking: `POST /applications/_search` `{groupIds}` → `appliedOffers`, `POST /applications/status`. Still one POST per offer — "1-click" = prefilled form + Send, no true zero-click apply (inferred from bundle; authenticated branch not exercised).

## Case B — external redirects (`applyingType: "ats" | "erecruiter"`)

**Detection:** detail level — `applyingType != "strefa"`; the target is right there in `applyFormUrlSegment` (absolute URL). Listing level — `badges.isQuickApply == false` (⇒ external, target unknown without the detail fetch).

**Frequency (live-verified 2026-12-08, whole board via 82 listing pages):** 4002 offers → `isQuickApply` true (strefa) **884 (22.1%)**, false (external) **3118 (77.9%)**. Case B dominates. Caveat: the freshest page 1 skews the other way — 20/32 strefa (62.5%) in the random top-of-board sample, while a mid-board page-40 sample was 5/10 erecruiter, 3/10 ats, 2/10 strefa. Fresh direct postings are often strefa; imported/syndicated older stock is external.

**Destination classification** (12 external URLs followed live with curl; classification by final domain + HTML markers):

| Destination type | Observed hosts (employer) | Notes |
|---|---|---|
| **Traffit** (PL ATS) | `scalo.traffit.com` (Scalo), `moondigo.traffit.com`, `nexio.traffit.com`, `mindboxgroup.traffit.com`, `in4ge.traffit.com` | `/public/form/a/{token}?source=pracuj.pl`; 5/12 of the random external sample — the single most common ATS here |
| **e-recruiter** | `system.erecruiter.pl:443` → 302 → `form.erecruiter.pl/form/{WebID}?protocolOfferId={offerId}` | own `applyingType`; UPVANTA, ALTEN, Netia, CHEFS CULINAR, OPI-PIB, Lufthansa Systems; board appends `thankYouPageUrl` + optional profile token; heavy mid-board presence |
| **SAP SuccessFactors career sites** | `careers.capgemini.com` (Capgemini), `nordea-bank-abp.contactrh.com` → `careers.nordea.com` (Nordea, `utm_campaign=pracuj`, `applySourceOverride=Pracuj`) | corporate career-site builders on SF |
| **Teamtailor** | `career.euvicba.com` (Euvic BA), `career.optiveum.com` (Optiveum) | |
| **Recruitify** (PL ATS) | `edge1s.recruitify.ai` (Edge One Solutions) | JS app shell |
| **Matchtly** (Ideamotive's own) | `app.matchtly.com/pages/apply/{token}?src=pracuj.pl` | Ideamotive was the #3 external employer (111 offers) |
| **Oracle Recruiting Cloud** | `stats.the-network.com/redirect/{uuid}` → `*.fa.us6.oraclecloud.com/hcmUI/…` (Diebold Nixdorf) | redirect-chain via the-network.com |
| **Company careers pages** | `itds.pl/it-jobs/…` (ITDS), `www.itconnect.pl/oferta/…?action=Aplikuj` (IT CONNECT, WordPress), `sii.pl/en/job-ads/id/…` (Sii — **Cloudflare-challenged even for curl**) | Sii was the #1 external employer (126 offers) |

No Greenhouse / Lever / Workable / SmartRecruiters / Recruitee observed on this board — the external ecosystem is Polish-market (Traffit, e-recruiter, Recruitify) plus big-corp career sites.

## Case A vs B detection at listing level

**Yes — `badges.isQuickApply` classifies without a detail fetch** (32/32 verified). But the listing gives no apply URL: to actually apply (or to know the ATS target / reference number / consent text) you need `GET /offers/{id}` — which the scraper already fetches for `description`/`technology_stack`, so apply data comes **for free** in the existing pipeline.

## Consents & legal requirements

- Per-employer GDPR clause: `attributes.applying.processingOfPersonalDataClause.shortText` (longText empty in all samples) — administrator identity, data rights, withdrawal contact; shown in the form's expandable "This is how the employer processes your data" section (live-verified in UI).
- Optional future-recruitment consent: `attributes.applying.strefa.futureRecruitmentAgreement.content` — rendered as checkbox only when non-null; submitted as the `FutureRecruitmentAgreement` form part. The two required acceptances (terms/privacy links in form footer) have no dedicated payload part (implied by submission — inferred).
- For Case B, consent is collected **on the external ATS side** — the board only discloses its own clause and the redirect; nothing to automate or store beyond that.

## Anti-bot / effort notes

- Main domain: unchanged Cloudflare JS challenge (see scraping doc) — the offer page, inline form, and the authenticated `/offers/api/*` path all need a real browser. **The anonymous application POST targets `apus-api.theprotocol.it`, which is not challenged.**
- reCAPTCHA **v3** (invisible, hidden badge CSS in bundle) must be minted in a real browser context on theprotocol.it origin, action `application_form`; server 403 ⇒ v2 checkbox fallback which is automation-hostile. Token enforcement strength unverified (no submit per hard rule).
- Antiforgery: same `GET /csrf-token` bootstrap as `_search`; missing pair → 401 (live-verified on `/applications`).
- Detail-fetch pacing: ≥2 s to avoid the transient Cloudflare 1010 TLS-fingerprint ban (scraping doc; no 1010 hit during this session).
- Destination-side protections vary: `sii.pl` Cloudflare-challenges curl; e-recruiter/traffit/teamtailor pages are plain GETs.

## Automation verdict

- **Case B (78% of board): trivially automatable up to the redirect** — the external URL is plain API data (`applyFormUrlSegment`). Actual submission per ATS is a separate, large per-vendor project (≥8 destination families observed, some Cloudflare/captcha-protected, all out of the board's control). Recommended scope: harvest + classify + open URL for the human.
- **Case A (22% of board): mechanism fully identified, feasible with a headless browser.** Pure-curl is blocked by reCAPTCHA v3 (token needs JS on theprotocol.it origin). With Playwright: pass Cloudflare once, `GET /csrf-token`, mint a v3 token via `grecaptcha.execute('application_form')`, then either replay the multipart POST to `apus-api.theprotocol.it/applications` or drive the real form. Effort: **~1–2 days** for the anonymous path. Risks: v3 score rejection → v2 checkbox fallback (breaks automation, needs human); unknown server tolerance for repeated applications; authenticated 1-click path additionally needs a candidate account (out of scope per hard rule — account creation unprobed).
- The existing scraper pipeline already fetches everything needed to route each offer (`applyingType` + `applyFormUrlSegment` in the detail response, `isQuickApply` in the listing).

## Example curl commands

```bash
# 1. antiforgery pair (same as scraping doc)
curl -sS -c cookies.txt 'https://apus-api.theprotocol.it/csrf-token' -H 'User-Agent: Mozilla/5.0 …'

# 2. classify the whole board at listing level (isQuickApply ⇒ strefa)
XSRF=$(awk '$6=="XSRF-TOKEN" {print $7}' cookies.txt)
curl -sS -b cookies.txt -X POST \
  'https://apus-api.theprotocol.it/offers/_search?pageNumber=1&orderby.field=Relevance&pageSize=50' \
  -H 'Content-Type: application/json' -H "X-XSRF-TOKEN: $XSRF" \
  --data '{"typesOfContractIds":[],"positionLevelIds":[],"cities":[],"workModeCodes":[],"onlyWithProjectDescription":false,"expectedTechnologies":[],"niceToHaveTechnologies":[],"excludedTechnologies":[],"regionsOfWorld":[],"keywords":[],"specializationsCodes":[],"isSupportingUkraine":false,"fromExternalLocations":false}'
# → offers[].badges.isQuickApply

# 3. per-offer apply routing (detail fetch — already in pipeline)
curl -sS 'https://apus-api.theprotocol.it/offers/01000000-9728-3687-4d6a-08df5543edf8' \
  -H 'User-Agent: Mozilla/5.0 …'
# → attributes.applying.applyingType: "strefa"|"ats"|"erecruiter"
#   attributes.applying.applyFormUrlSegment: "aplikuj/…" | absolute external URL

# 4. safe endpoint probes (Case A submit endpoint — do NOT POST real data)
curl -sS -X OPTIONS 'https://apus-api.theprotocol.it/applications' \
  -H 'Origin: https://theprotocol.it' -H 'Access-Control-Request-Method: POST' -D -
# → 204, access-control-allow-methods: *,POST,DELETE,PUT,OPTIONS
curl -sS -X POST 'https://apus-api.theprotocol.it/applications' -H 'User-Agent: Mozilla/5.0 …'
# → 401 (antiforgery wall; same as _search without cookies)

# 5. follow a Case B redirect (classification only)
curl -sS -L --max-redirs 10 -A 'Mozilla/5.0 …' \
  'https://system.erecruiter.pl:443/FormTemplates/RecruitmentForm.aspx?WebID=3ffffd99218a48bb929d5f38cbedd54a&protocolOfferId=01000000-9728-3687-10e6-08df552a52f8' \
  -w '%{url_effective}\n'
# → https://form.erecruiter.pl:443/form/{WebID}?protocolOfferId=…
```

**Pitfalls recap:** (1) `applyFormUrlSegment` for strefa is NOT a working URL (redirects home) — entry is the offer page's inline form; (2) listing level gives only `isQuickApply`, no target URL; (3) anonymous POST goes to apus-api (no Cloudflare) but authenticated POST goes to the challenged main domain; (4) fresh offers skew strefa — don't extrapolate page-1 ratios to the board; (5) `?source=pracuj.pl` params are syndication attribution, not authentication; (6) reCAPTCHA v3 failure silently degrades to a v2 checkbox wall only visible in a browser.
