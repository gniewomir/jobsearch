# nofluffjobs.com — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl). Board API shape reused from `docs/scraping/nofluffjobs.com.md` (the `/api/…` JSON API, SSR Angular bundle analysis). ~350 live requests, 317 distinct offers detail-sampled; **no application was ever submitted, no account created** — probing stopped at endpoint + payload identification, per mission rules.

## How applying is initiated (offer-level apply data)

The "Aplikuj" button (`#applyButton`, rendered SSR on every offer page, footer) does **not** link anywhere. It is an Angular component whose behavior is decided client-side from the offer detail's **`apply` object** (`GET /api/posting/{url-slug}`, the same detail fetch the scraper already does for description/tech-stack — see `docs/scraping/nofluffjobs.com.md` §"Extracting job offer content"). The `apply` object is **absent at listing level** (live-verified: `GET /api/posting` and `POST /api/search/posting` items enumerate exactly 21 keys — `category, flavors, fullyRemote, help4Ua, highlighted, id, location, logo, name, onlineInterviewAvailable, posted, reference, regions, renewed, salary, searchBoost, seniority, technology, tiles, title, topInSearch, url` — no apply-ish key whatsoever).

Detail-level apply-related fields (all live-verified across 317 offers):

| Field | Type | Observed values / shape | Notes |
|---|---|---|---|
| `apply.option` | string | `"email"` (78/317, 24.6%) or `"url"` (239/317, 75.4%) — **the** discriminator | never missing, no other values |
| `apply.email` | string | present as key on ~50% of offers, **always `""`** | employer's real address never exposed; NFJ relays |
| `apply.url` | string | **never present** in anonymous responses (0/317) | exists in client shape; would mean external (see Case B) |
| `apply.externalPortalLinks` | array | present on ~63% of offers, **always `[]`** (0/317 non-empty) | suggests multi-portal support, never populated anonymously |
| `apply.referenceNumber` | string | `"27288"`-style on 37/177, `""` otherwise | employer's vacancy reference |
| `apply.leadCollection` | bool | `true` on 1/317 (a HU-market offer) | lead-collection variant (see Consents) |
| `apply.leadCollectionInfoClause` | string | employer-specific GDPR clause (non-empty on lead offers + some others) | |
| `applyForm.controls[]` | array of `{name, required}` | `PHONE_NUMBER`(req), `CV`(req), `LINKEDIN`, `MSG_TO_RECRUITER`, `GITHUB` (all opt) | present on 297/317 incl. many `url` offers → **NOT a flow discriminator** |
| `consents` | object | `{infoClause, personalDataRequestLink[, currentConsent(+Label/Msg/Required), futureConsent(+…), customConsent(+…), additionalConsents]}` | non-empty on 158/317, incl. 66 `url` offers → also **NOT a discriminator** |
| `applicationStoragePeriod` | object | `{lengthInMonths: 6}` on ~99% (one 12, one 60), plus `futureConsentLengthInMonths` when future consent configured | NFJ retains the application 6 months by default |
| `applicationStatusHistory` | — | **never present** in anonymous responses (0/317) | logged-in candidate state only |

Client-side flow decision (reverse-engineered from JS bundle, live-verified behaviorally via SSR HTML):

```js
isExternal = !!(apply && ((!apply.option && apply.url) || (apply.option && apply.option === "url")))
isLead      = !!apply?.leadCollection
```

- `option === "email"` (Case A) → button enabled immediately; click opens the **NFJ-hosted application modal** (`nfj-posting-apply-internal-step-application`).
- `option === "url"` (Case B) → button rendered `disabled` SSR with an `open_in_new` icon; on load the client solves reCAPTCHA v3 (action `externalApply`, non-interactive), calls the redirect API, caches the response, then click shows a 3-second "redirecting" loader and navigates to a server-side redirect URL. If `isLead`, the button instead opens a **lead-collection modal** (name + email → `POST /api/lead`, captcha action `lead`).
- Google JSON-LD on the SSR offer page carries `directApply`: **`true` for `email`-option offers, `false` for `url`-option offers** (verified on both) — a redundant HTML-level confirmation of the same split.

## Case A — board-hosted CV submission (`apply.option === "email"`)

**Live-verified facts:**

- **Endpoint**: `POST https://nofluffjobs.com/api/apply`, **`multipart/form-data` ONLY**. A JSON body gets HTTP 415 `"Content-Type 'application/json' is not supported."` + `accept: multipart/form-data` response header.
- **Multipart parts** (from the client's `apply()` builder — `new FormData` + `postingsApi.apply(u)`; part names live-verified via error-path probing):
  - `application` — a **JSON string part** (`type=application/json`) with all form fields + captcha + a `token` timestamp (cache-buster):
    - `postingId` (= the detail `id`; note the `id`-vs-`url` caveat in `docs/scraping/nofluffjobs.com.md`), `name`, `email`, `cities` (chosen work locations), `knownLanguages`, `homeCountry`, `appliedFromPostingRegion`, `github`, `linkedin`, `phoneNumber`, `msgToRecruiter` (≤2000 chars), `rememberMe` (bool), `consents` (flattened `infoClause` + `currentConsent`/`futureConsent`/`customConsent` objects + `additionalConsents`), `resumeName` (when applying with a stored profile CV), `gRecaptchaCode`, `gRecaptchaVersion` (`"3"`/`"2"` — an enum; `"V3"` string is rejected on the sibling endpoint), `clientId` (GA client id), `offerVersion` (also appended as its own part when the offer has one).
  - `cv` — the raw CV **file** part (when a new file is attached; omitted in favor of `resumeName` when a stored profile CV is selected).
  - `video` — optional recorded video-intro file part.
  - `offerVersion` — optional string part.
- **Auth: NONE required to submit.** NFJ supports **apply-without-account** ("Aplikuj bez logowania" is in the page copy). The modal keeps a `rememberMe` checkbox: after a successful anonymous apply, the response carries a `SignUpCode` response header; the client can then call `POST /api/candidates/signup-in` with `{email, userName, applicationId}` + that header to auto-create an account (client-side, `observe:"response"`; also `tempCandidateStorage` persists `applicationId` locally). All verified in code; the success response itself could not be observed without submitting — **inferred**.
- **Captcha (hard gate)**: `reCAPTCHA v3`, action **`apply`**, site key `6LfXj0kaAAAAAE_h6Ts54Q2CZuqigJZNIR4frmHN`; low-score fallback to interactive v2 (`solveCaptchaV2`/`getInteractiveCaptcha`, second key `6Ld8FCoTAAAAAAeUyfEJdqu_GZoQesO5yK5sWqdd`). **Server validates the token against Google** — live-verified: multipart `application` part with dummy `validation.gRecaptchaCode` → **HTTP 403 `"Error in recaptcha validation"`**; part omitted → 400/NPE on `RecaptchaRequest.getGRecaptchaVersion()` (the field is checked before anything else, before posting validation — safe to probe).
- **Expected response** (code-derived, inferred): body `{applicationId, candidateExists, storedUntil, candidateDataChanged: {fields[]}}` + `SignUpCode` header. Error taxonomy (client-side handling, code-derived): `404` → offer expired; `PRIVATE_RELAY_EMAIL` error type → applicant used a relay address; message `"Application resume mismatch with candidate profile resume!"` → CV conflicts with the logged-in profile's CV; captcha failure dialog with Retry.
- **CV upload mechanics**: single request, file goes **inside the same multipart POST** (no separate upload endpoint for anonymous applies). Accepted MIME types (client config): `application/pdf`, `.docx`, `.doc`, `.odt`, `text/plain`, `application/rtf`, `text/rtf`, Apple Pages, `application/octet-stream`; **max size 5192 KB (~5 MB)**; **limit 1 file**.
- **CV parsed into a stored profile?** For logged-in candidates yes — profile CVs live server-side at `GET/POST /api/candidates/my-profile/resumes` (multipart part name `resume`, `?default=true`, up to 10 stored docs, `PUT/DELETE …/resumes/{id}`), and the modal pre-fills name/email/github/linkin/phone/CV from `GET /api/candidates/my-profile`. The apply modal pre-selects the **default stored resume**; applying then sends just `resumeName` (no re-upload) → that is the "1-click apply": one click for a logged-in candidate with a default CV, but **the reCAPTCHA token is still minted per submission** (invisible v3 in-browser).
- **Session mechanics** (for the candidate account path, all code-derived — NOT registered, per rules): `POST /api/login` with `Authentication: <email>:<hash>` header → `session: <id>:<hashSalt>` response header; subsequent API calls sign a per-request `Authentication-Candidate` header from `{sessionId, hashSalt}`. The Angular interceptor also adds `NFJ-Global-Context` (telemetry blob) to every POST/PATCH/PUT — **not enforced server-side** (all probes above succeeded without it). No CSRF token anywhere — auth is header-signed instead.

**Fields NOT collected**: no expected-salary field, no cover-letter file (only the ≤2000-char `msgToRecruiter` text), no date-of-birth etc. `applyForm.controls` lets employers mark `PHONE_NUMBER`/`CV` required and toggle LINKEDIN/GITHUB/MSG_TO_RECRUITER visibility; phone + CV were required on 165/165 offers that publish `applyForm`.

## Case B — external redirects (`apply.option === "url"`)

**Detection (live-verified)**: `apply.option === "url"` at detail level — that's all it takes. 75% of the board (239/317 sampled: 71% relevance-sorted, 83% newest-sorted, 76% random-page sample — board-wide ≈ **3 of 4 offers are Case B**). Corroborating but redundant signals: SSR JSON-LD `directApply: false`, disabled apply button with `open_in_new` icon SSR'd as `disabled="true"`.

**Redirect mechanics (reverse-engineered from JS; POST live-verified, GET blocked)**:

1. On page load the client POSTs `https://nofluffjobs.com/api/posting/{slug}/redirect` with JSON `{gRecaptchaCode, gRecaptchaVersion}` + region query params. Live probe: correct shape with dummy token → **403 `"Error in recaptcha validation"`**; `{}` → same; malformed version (`"V3"`) → 400 `"Failed to read request"` (enum accepts `"3"` / `"2"`). Response (inferred from client): `{id: <redirectId>, duplicate: bool}`.
2. Click → loader dialog → browser navigates to `GET https://nofluffjobs.com/api/posting/{slug}/redirect/{redirectId}` which **30x-redirects to the external destination** (inferred; the fallback link in the loader dialog points at this internal URL). Guessing ids (references, small ints, emission codes) → uniform **500**; the id is not guessable and issuance is captcha-gated → **the external destination URL is unobtainable anonymously via curl**. Destination vendors could therefore **not** be classified live (the mission's vendor table is empty-by-evidence, not by omission). To resolve destinations later: one real browser session (which passes v3) to mint a token → replay the POST with curl → follow the GET with curl; or observe `Location` in DevTools during one manual click.

**Destination classification table (observed)**:

| Observable | Result |
|---|---|
| `apply.externalPortalLinks` | `[]` on 317/317 — vendor/destination never leaks at detail level |
| `apply.url` | never present anonymously (0/317) |
| `POST /api/posting/{slug}/redirect` w/o valid captcha | 403 — destination unreachable |
| `GET …/redirect/{guessed-id}` | 500 — ids non-guessable |
| (inferred) | per client code the destination arrives only as the GET's redirect target; known PL-market NFJ advertisers (Sii, Upvanta, Ideamotive, HARMAN, …) dominate the `url` group, consistent with employer-ATS/career-portal targets, but **unverified — do not hardcode vendor assumptions** |

## Case A vs B detection at listing level

**Not possible.** Live-verified: neither `GET /api/posting` nor `POST /api/search/posting` items carry any apply-related field (21-key enumeration, no `apply`, no option). Classification requires the **per-offer detail fetch** — which the pipeline already performs for `description` and `technology_stack` (see `docs/scraping/nofluffjobs.com.md`), so `apply.option` comes **free** there. Alternatives ranked: (1) read `apply.option` from the existing detail fetch — zero extra requests; (2) SSR offer HTML JSON-LD `directApply` — one heavy HTML fetch, redundant; (3) nothing at listing level.

Pitfall: don't use `applyForm`/`consents` presence as a proxy — both appear on many `url` offers (66/200 had consents, 176/200 had applyForm in the sample). Also don't trust `apply.email` — it's an empty string half the time regardless of option.

## Consents & legal requirements

- `consents.infoClause` + `consents.personalDataRequestLink` — employer GDPR info clause + DPO contact; present together on every offer that has consents (158/317).
- `currentConsent` (31 offers) — required checkbox: consent to process **this** application (checkbox state is sent inside the `application` JSON part; the server presumably rejects unchecked-required — inferred, unreachable past captcha).
- `futureConsent` (34 offers) — consent to store data for **future** recruitments; extends `applicationStoragePeriod` from 6 months to the offer's `futureConsentLengthInMonths` (e.g. 12); the apply-success receipt shows "stored until" date.
- `customConsent`/`additionalConsents` — employer-defined extra checkboxes; all flow into the same flattened `consents` object in the payload.
- `applicationStoragePeriod.lengthInMonths` — default **6** months retention of the CV/application.
- `PRIVATE_RELAY_EMAIL` — relay/alias addresses (e.g. Apple Hide My Email) are rejected server-side with a distinct error type.
- Lead variant: `apply.leadCollection: true` (1/317, a HU-market offer) → modal collects just name + email + `leadCollectionInfoClause` terms → `POST /api/lead` (captcha action `lead`); NFJ forwards the lead, employer receives contact request not a full application.

## Anti-bot / effort notes

- **reCAPTCHA v3 (invisible) on every apply-related endpoint** (`apply`, `externalApply`, `lead`, `refer` actions), **validated server-side against Google** — live-verified 403 on both `/api/apply` and `/api/posting/{slug}/redirect` with dummy tokens. v2 interactive fallback exists for low v3 scores. This is the single hard blocker for pure-HTTP automation of Case A (and Case B destination discovery).
- No CSRF tokens; auth via signed headers only. `NFJ-Global-Context` POST header is optional telemetry (all probes passed without it).
- CloudFront edge: plain curl with a browser UA works from a residential PL IP with **zero** friction across ~350 requests (no 429s, no challenges, no login walls on reads). However, the **Cursor-hosted browser (proxy/datacenter egress) got HTTP 403 "request could not be satisfied" from CloudFront on every page, including the homepage** — datacenter/VPN IPs are blocked at CDN level. Run any future browser-based apply automation from a residential IP.
- No Cloudflare. SSR pages load `main.5def6546667b0ff1.js` + lazy chunks, all public — full flow logic (endpoints, part names, enums, error messages) is readable from the bundles, as this recon did.

## Automation verdict

| Goal | Feasible today? | Mechanism / blocker | Effort |
|---|---|---|---|
| Classify A vs B per offer | ✅ yes, free | `apply.option` from the detail fetch the pipeline already makes | trivial |
| Case A: submit CV fully headless (curl/requests) | ❌ blocked | `POST /api/apply` demands a **server-validated reCAPTCHA v3 token**; everything else (multipart shape, fields, no-auth) is fully mapped | token minting impossible headless |
| Case A: submit CV via real-browser automation | ⚠️ plausible | Playwright/CDP session with warmed profile solves v3 silently; fill modal (name, email, phone, cities, consents, CV), submit; or replay: mint token in browser → replay multipart POST with curl. Untested (submission forbidden by mission rules) | medium — needs a disposable but trustworthy-looking Google session; v3 scores gate silently |
| Case A: 1-click via stored candidate profile | ⚠️ plausible, needs account | create account once (manual), upload default CV via `POST /api/candidates/my-profile/resumes`, then per-apply: logged-in modal pre-filled + still captcha per submit | medium; account session management (signed `Authentication-Candidate` headers) is fiddly |
| Case B: resolve external destination URLs | ❌ blocked anonymously | redirect id issuance is captcha-gated; `externalPortalLinks`/`apply.url` never leak; guessing ids → 500 | needs one browser-assisted token, then trivial |
| Case B: automate application at the ATS | out of scope | destination unknown (see above); per-vendor work (Greenhouse/Lever/… each have their own flow) | large, unknown until destinations resolve |

**Recommended pipeline change**: when scoring/shortlisting, record `apply.option` (already in every detail fetch) and mark ~75% of the board as `external_apply` — for those, an automated application cannot proceed through NFJ at all; the human takes over at the external portal. For the ~25% `email`-option offers, an automatable path exists end-to-end **up to** the captcha token; realistically that means browser-assisted submission or manual shortlist-driven applying, not pure HTTP.

## Example curl commands

```bash
UA='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

# 1. Per-offer apply data (option discriminates Case A "email" vs Case B "url")
curl -sS "https://nofluffjobs.com/api/posting/<url-slug>" -H "User-Agent: $UA" -H 'Accept: application/json' \
  | jq '{option: .apply.option, lead: .apply.leadCollection, consents: (.consents|keys), storage: .applicationStoragePeriod}'

# 2. Case A submission — DO NOT RUN against a real offer (would submit an application).
#    Shape verified up to the captcha gate (fake token → 403 "Error in recaptcha validation"):
curl -sS -X POST 'https://nofluffjobs.com/api/apply' -H "User-Agent: $UA" \
  -F 'cv=@cv.pdf;type=application/pdf' \
  -F 'application={"postingId":"<offer-id>","name":"…","email":"…","cities":["Warszawa"],"phoneNumber":"…","msgToRecruiter":"…","appliedFromPostingRegion":false,"knownLanguages":[],"rememberMe":true,"consents":{"infoClause":"…","currentConsent":{"currentConsent":true}},"gRecaptchaCode":"<live v3 token, action=apply>","gRecaptchaVersion":"3","token":"<epoch-ms>"};type=application/json'
# (JSON body → 415: endpoint is multipart-only; omit the validation object → 400 NPE naming RecaptchaRequest)

# 3. Case B redirect-id issuance — same captcha gate (fake token → 403):
curl -sS -X POST 'https://nofluffjobs.com/api/posting/<url-slug>/redirect?salaryCurrency=PLN&salaryPeriod=MONTH' \
  -H "User-Agent: $UA" -H 'Content-Type: application/json' \
  --data '{"gRecaptchaCode":"<live v3 token, action=externalApply>","gRecaptchaVersion":"3"}'
# → (inferred) {"id":"<redirectId>","duplicate":false}; then
curl -sS -o /dev/null -w '%{http_code} %{redirect_url}\n' \
  "https://nofluffjobs.com/api/posting/<url-slug>/redirect/<redirectId>" -H "User-Agent: $UA"
# (guessed ids → HTTP 500; the redirect target — external ATS — only materializes with a captcha-issued id)
```
