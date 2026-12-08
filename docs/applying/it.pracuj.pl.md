# it.pracuj.pl — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl + curl_cffi; no accounts created, no applications submitted).

Cross-ref: API surface, TLS-fingerprint gating and anti-bot details in [docs/scraping/it.pracuj.pl.md](../scraping/it.pracuj.pl.md). Not repeated here except where apply-related.

TL;DR: **every** apply goes through one board funnel `https://www.pracuj.pl/aplikuj/{slug},oferta,{id}`, which is a **login wall** (candidate account required, pracuj.pl's `login.pracuj.pl`). What differs per offer is what happens *after* auth: a board-hosted form ("strefa"), a board-mediated 1-click proxy into e-recruiter, or a redirect out to an external ATS/careers-page form. Listing-level `isOneClickApply` is a verified-perfect discriminator for "board-mediated" vs "external-only".

## How applying is initiated (offer-level apply data)

- **Detail** (`GET https://massachusetts.pracuj.pl/offer/{id}/composed` via curl_cffi): `offer.attributes.applying` carries the whole apply config. Fields observed on 48/48 sampled offers (all keys present on every offer):
  - `applyUrl` — **always** `https://www.pracuj.pl/aplikuj/{slug},oferta,{id}` (the board funnel; never the external URL directly) — live-verified 48/48
  - `applyProxy.applyUrl` — same funnel URL + `multiApplyingEnabled` (false everywhere), `multiApplying` (always `[]` in sample)
  - `oneClickApply` (bool), `referenceNumber` (mostly `""`; saw `"WAK/2026/08/6"` once), `contactPhone` (null everywhere), `remoteRecruitment`, `letter` (null on 48/48 — cover-letter config slot, never populated in sample), `formBranding` (employer logo/banner on the apply page)
  - **exactly one** of three mutually exclusive sub-objects: `strefa` (board-hosted zone) / `ats` (external ATS form) / `eRecruiter` (e-recruiter platform form) — live-verified: in all 48 offers the two non-applicable ones are `null`
- **Listing** (`GET .../jobOffers/listing/grouped`): per grouped offer — `isOneClickApply`, `isOptionalCv`, `isSuperOffer`, `isFranchise` (see below for verified meanings of the first two). No apply URLs at listing level.
- **Offer HTML page** (`www.pracuj.pl/praca/...,oferta,{id}` via curl_cffi): "Aplikuj" button links to `/aplikuj/{slug},oferta,{id}?apid={uuid}&oca=None&acv=0` — `apid` = applicationProcessId (UUID), `oca` = one-click status ("None" when anonymous), `acv` = attachedCV (0/1) — live-verified.

## Case A — board-hosted CV submission ("strefa")

**Classification:** `applying.strefa != null` → 12/48 offers (25%) in the sample. `strefa` contains: `optionalCv`, `questionnaireAfterApply` / `questionnaireAfterApplyEnabled` (post-apply survey), `useOldQuestionnaire`, and `agreementsAcquisition` — per-employer RODO consent texts, e.g. Wavestone (offer 1005246330): current-recruitment ("Wysyłając zgłoszenie rekrutacyjne, zgadzam się na przetwarzanie danych w celu prowadzenia rekrutacji…") + future-recruitment clauses, each `{acquire: bool, text}` — live-verified.

**Flow, traced step by step:**

1. **Entry point** — offer page → `/aplikuj/{slug},oferta,{id}?apid=...` — live-verified.
2. **Login wall** — anonymous fetch of `/aplikuj/...` SSRs the **AuthPage** app (`appName: "AuthPage"`, chunks from `candidate.gpcdn.pl/auth-page/{build}/`), copy: *"Log in to access quick apply, saved offers, CV management, and more!"* — live-verified for strefa, ats and eRecruiter offers alike. **A candidate account is mandatory even to see the form; there is no anonymous apply.**
3. **Auth gateway** `https://login.pracuj.pl` (Next.js, behind Cloudflare). From the auth-page JS bundles — live-verified by reading chunk code, endpoints confirmed by harmless probes (see below):
    - `GET /api/public/users?email={email}` — account existence check. Open to plain curl: nonexistent email → `404 [{"statusCode":40400,"message":"User … not found"}]` — live-verified (RFC-2606 `@example.com` address).
    - `POST /api/public/users/sign-in` — credentials login (JSON body)
    - `POST /api/public/users/sign-up`, `/sign-up/no-password` (passwordless signup), `/api/public/users/confirm`
    - `POST /api/public/emails/login-pin` — email PIN-code login (`{userEmail}`)
    - `POST /api/public/password`, `/api/public/password-strength`, `/api/public/emails/password-reset`, `/api/public/emails/account-confirmation`
    - Social: Google / Apple / Facebook (`/api/public/signup-{provider}-user`, `{agreements, emailOriginId}`) and Google One Tap (`/api/public/signin-google-one-tap` with `{idToken}`) — provider list live-verified from bundle strings
    - `GET /api/public/agreements/content?codes=...` — consent/agreement texts
    - **CSRF**: server-side same-origin check on Origin/Referer — `POST /api/public/password-strength` without Origin → `403 {"message":"CSRF validation failed","statusCode":40399}`; adding `Origin: https://login.pracuj.pl` → `200 {"rules":[...]}` — live-verified. The client also fetches `{baseURL}/csrf-token` and sends `X-Xsrf-Token` on writes; plain GET of `/csrf-token` 404s (RSC-internal route). No Turnstile/reCAPTCHA markers found in the SSR'd auth-page or login landing markup (may load dynamically — unverified).
4. **Session**: access token `_gpauth`, refresh token `_gpauthrt` (config keys `accessTokenKey`/`refreshTokenKey`), HttpOnly cookie `gp_http_only_auth`, cookie domain `.pracuj.pl` — live-verified from embedded runtimeConfig. Post-login funnel state is carried in URL params: `apid` (applicationProcessId), `oca`, `acv` (attachedCV), `oid`, `aupid`, `provider`, `multiAtsId`, `returnUrl`.
5. **The form itself + submission**: served by the authenticated candidate app; form API on **`https://alabama.pracuj.pl`** (`alabamaGatewayAddress` in runtimeConfig; ASP.NET behind Cloudflare). What's verifiable without an account:
    - `GET https://alabama.pracuj.pl/forms/{offerId}/clauses` → `200 []` — open to plain curl (GET-only: `OPTIONS` → `405, allow=GET`) — live-verified on 14 offers (all strefa + eRecruiter samples returned empty; the real per-employer consents come from `strefa.agreementsAcquisition`, not this endpoint, for the offers sampled)
    - Guessed sibling paths (`/forms/{id}`, `/fields`, `/schema`, `/consents`, `/apply`, with and without `Authorization: Bearer …`) → 404 — live-verified. **The actual submission endpoint + payload were NOT captured** (would require an authenticated session; no account was created, per hard rule). Inferred from the funnel shape: a POST to an alabama `/forms/{offerId}/...` route with the `_gpauth` token, payload = stored profile + attached CV id + per-employer consent acceptances.
6. **CV & profile**: the account has a stored CV/profile (auth-page copy: "CV management"; `attachedCV`/`acv` param; onboarding flow at `onboarding.pracuj.pl`, cookie `gp_isInOnboardingProcess`; CV creator at `cv.pracuj.pl`). **1-click apply** (strefa offers all have `oneClickApply=true`) re-uses that profile: "quick apply" = confirm + submit with stored CV — inferred from flags + funnel params, not observed end-to-end. CV upload mechanics (multipart endpoint, formats, size limits) live on the authenticated side — unverified.
7. **Post-apply**: `dziekujemy.pracuj.pl` ("thank-you-page" app, `candidate.gpcdn.pl/thank-you-page/{build}`) — live-verified reachable (200, title "Dziękujemy | Pracuj.pl"). Its bundle confirms the apply result model: `applicationId(s)`, `applicationProcessId`, `attachedCV`, `oneClickApply`, `surveyQuestionCount/Answered` (strefa post-apply questionnaire), `mirrorOffersIds` (multi-apply), `eRecruiterApplicationProcessId` — bundle-verified, flow not executed.

**Verified vs inferred (Case A):** entry point, login wall, auth endpoints + CSRF mechanics, token keys, alabama gateway + open clauses endpoint, consent texts, thank-you domain = **live-verified**. Submission endpoint/payload, 1-click semantics, CV upload formats/limits, captcha-on-login = **inferred** (need one authenticated capture).

## Case B — external redirects

**Classification:** `applying.ats != null` (32/48, 67%) or `applying.eRecruiter != null` (4/48, 8%). Both carry `formUrl` (the external form), `optionalCv`, `formMode: "single"` (multi-mode never seen), `multiApplying` (always `[]`). The candidate still starts at the board funnel (`applyUrl` = `/aplikuj/...`); the external URL is only in `formUrl`.

- **eRecruiter offers are a hybrid (call it A′):** all 4 in the sample have `oneClickApply=true` — pracuj.pl mediates the application through its own funnel and proxies it into e-recruiter (hence `applyProxy`); the raw form (`system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?WebID={guid}`, legacy ASP.NET WebForms, ~152 KB form page with offer title) is also directly reachable — formUrl live-verified.
- **Plain ATS offers** (`oneClickApply=false`): after the login wall the candidate is handed to `ats.formUrl` (observed handoff URLs carry tracking: `utm_source=pracuj.pl` on sii.pl, `?sourceId=` on recruitify, `gh_src` on greenhouse) — inferred handoff step (post-auth), formUrls live-verified.

### Destination classification (37 Case B offers of the 48 sampled, live-followed with curl_cffi)

| class | final host pattern | offers | notes |
|---|---|---|---|
| **Traffit** | `{tenant}.traffit.com/public/form/a/{hash}` | 12 | Mindbox ×7, REALCORE, VASCO, Neontri, Integral Solutions |
| **Company careers sites** | employer domains | 16 | sii.pl ×9 (own POST form, **Cloudflare Turnstile** on apply form), itds.pl ×2, avsystem.com (HubSpot CMS, `hsLang`), sollers.com, kariera.assecods.pl, kariera.comarch.pl (SPA → `/#/form/step/1/`); +1 outside sample: akademiaerp.com (optionalCv=true) |
| **e-recruiter** | `system.erecruiter.pl/FormTemplates/RecruitmentForm.aspx?WebID={guid}` | 4 | ALTEN + 3; board-mediated (OCA=true) |
| **Recruitify** | `{tenant}.recruitify.ai/job/{uuid}` | 3 | PEOPLEVIBE, Cyclad, NESS |
| **Greenhouse** | `grnh.se/{code}` → `job-boards.eu.greenhouse.io/{tenant}/jobs/{id}` | 1 | COHERENT SOLUTIONS — shortlink expands via 302 |
| **Elevato** | `{tenant}.elevato.net` | 1 | Ailleron |

No Lever/Workable/SmartRecruiters/Recruitee encountered in this sample. Beware false positives when classifying careers sites by HTML markers: sii.pl's page contains "SuccessFactors"/"Workday" strings that are job-ad content, not ATS markers — verify the form action, not word matches.

## Case A vs B detection at listing level

**Yes — classify without a detail fetch.** Live-verified on 48 offers (detail) cross-checked against the same offers' listing rows:

| listing flag (group level) | detail equivalent | meaning |
|---|---|---|
| `isOneClickApply` | `applying.oneClickApply` — **identical on 48/48** | `true` ⇒ board-mediated apply (strefa **or** eRecruiter proxy — both flow through pracuj.pl's own funnel with stored profile); `false` ⇒ plain external ATS form only |
| `isOptionalCv` | `(ats\|eRecruiter\|strefa).optionalCv` | 1/219 listing offers `true` (PracBaza 1005238217, `ats.optionalCv=true`); CV is otherwise mandatory |
| `isSuperOffer` / `isFranchise` | — | promo/board cosmetics, not apply mechanics |

Frequency (Kraków IT sample): listing `isOneClickApply=true` on 57/219 (26%); detail sample 16/48 board-mediated (12 strefa + 4 eRecruiter, 33%) — consistent within noise. Caveat: the listing flag cannot split strefa vs eRecruiter (both OCA=true) — that split needs the detail fetch (`applying.strefa` vs `applying.eRecruiter`), but both are pracuj-mediated, so for "can we apply through the board?" the listing flag suffices.

## Consents & legal requirements

- Per-employer RODO consents for board-hosted apply are in `applying.strefa.agreementsAcquisition` (current-recruitment clause mandatory-ish, future-recruitment clause `{acquire, text}`) — the texts are employer-authored (Wavestone example above) — live-verified.
- Login gateway serves agreement texts via `GET /api/public/agreements/content?codes={code,...}` — bundle-verified.
- Signup requires `agreements` acceptance (social-signup payload `{agreements, emailOriginId}`) — bundle-verified.
- `alabama.pracuj.pl/forms/{offerId}/clauses` exists as an open endpoint for form clauses — returned `[]` on all 14 offers probed; the operative consents for strefa offers live in the detail JSON instead.

## Anti-bot / effort notes

- Same Cloudflare setup as scraping (see scraping doc): HTML pages need curl_cffi Chrome TLS impersonation; `massachusetts` detail endpoint too. **But** `login.pracuj.pl`'s JSON API is reachable with plain curl when the `Origin` header is set (CSRF is an Origin check, not a fingerprint gate) — live-verified. Listing + clauses endpoints: plain curl.
- No captcha markers in the SSR'd auth-page/login/apply markup; Cloudflare Turnstile was observed on an external destination (sii.pl's own form), not on pracuj.pl itself. Assume pracuj.pl can add Turnstile on the login form dynamically — unverified.
- No rate limiting encountered during probing (consistent with the scraping doc's 25-request finding).
- `robots.txt` content-signal rules from the scraping doc apply to applying too (ai-train=no etc.) — compliance call for the pipeline.

## Automation verdict

**Case A (board-hosted + eRecruiter proxy) — automatable in principle, one manual step missing.** The auth surface is fully mapped and API-friendly (JSON, Origin header, no captcha observed, tokens are long-lived cookies). What is feasible today: classify offers (listing flag), drive a logged-in session (`_gpauth`) and hit the alabama apply form API. What is blocked/unknown: the exact **submit** endpoint + payload (needs a one-time authenticated capture with a real account — a human with an account + browser devtools, ~30 min, then ~1–2 days of pipeline work). Account creation itself cannot be fully automated (email confirmation PIN) — one manual account is the pragmatic floor. Hard-rule note: this recon stopped at endpoint+payload-shape identification; nothing was submitted.

**Case B (external ATS) — detection is automatable, submission is not unified.** `isOneClickApply=false` + `applying.ats.formUrl` gives the exact external destination (verified taxonomy above); filling those forms means per-vendor integrations (Traffit, Greenhouse, …) each with their own anti-bot (Turnstile on sii.pl already) — treat as handoff targets for a human or future per-ATS modules, not one flow.

**Effort estimate:** A/B classification into the pipeline = trivial (flags already in listing data; ~half a day incl. tests). Full Case A submission = blocked on one authenticated capture + then ~1–2 days. Case B submission = out of scope for a single mechanism.

## Example curl commands

```bash
# Listing: apply flags per offer (no detail fetch needed for A/B classification)
curl "https://massachusetts.pracuj.pl/jobOffers/listing/grouped?rd=30&wm=home-office&wm=full-office&wm=hybrid&wp=Krak%C3%B3w&p=30&pn=1&rop=50&iwhpl=true&subservice=1&languageCode=en" \
  -A "Mozilla/5.0" | jq -r '.groupedOffers[] | .isOneClickApply as $oca
      | .offers[] | "\(.partitionId) oca=\($oca)"'

# Detail (curl_cffi — endpoint is TLS-gated): full applying object = Case A/B ground truth
python - <<'EOF'
from curl_cffi import requests as cr
a = cr.get("https://massachusetts.pracuj.pl/offer/1005246330/composed?languageCode=en",
           impersonate="chrome", timeout=30).json()["offer"]["attributes"]["applying"]
kind = "strefa" if a["strefa"] else ("eRecruiter" if a["eRecruiter"] else "ats")
print(kind, "| funnel:", a["applyUrl"])
EOF

# Login API surface (probed safely, no account):
curl "https://login.pracuj.pl/api/public/users?email=someone@example.com"      # existence check
curl -X POST "https://login.pracuj.pl/api/public/password-strength" \
  -H "Origin: https://login.pracuj.pl" -H "Content-Type: application/json" \
  -d '{"password":"x"}'     # without the Origin header → 403 "CSRF validation failed"

# Open board-side form endpoint:
curl "https://alabama.pracuj.pl/forms/1005246330/clauses"    # → []

# Anonymous view of the apply funnel (login wall):
python - <<'EOF'
from curl_cffi import requests as cr
h = cr.get("https://www.pracuj.pl/aplikuj/senior-ai-software-engineer-gliwice-bojkowska-37c,oferta,1005246330",
           impersonate="chrome", timeout=40).text
assert '"AuthPage"' in h and 'Log in to access quick apply' in h
EOF
```
