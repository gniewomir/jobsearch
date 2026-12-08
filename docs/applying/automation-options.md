# Automation options — cross-board summary

Investigation basis: the seven per-board recon docs in this folder (all live-verified **2026-12-08**; per-claim verification status lives in those docs, not here). Every verdict below inherits their evidence level — `⚠️ likely` means the blocking fact is verified but the final submission step was never exercised (no application may be sent during recon).

## Scope & definitions (interpretation of the questions)

- **Automation tiers** compared:
  1. **No browser** — pure HTTP (curl/requests; curl_cffi where a board TLS-fingerprints).
  2. **Headless browser** — automated headless Chromium (Playwright headless, default fingerprint).
  3. **Automated real browser** — Playwright **headed**, persistent/warmed profile, real cookies ("real" browser context).
- **"No captcha solving"** means: no third-party solver services and no interactive captcha solving by a human at submission time. Score-based invisible captchas (reCAPTCHA v3) and managed Cloudflare Turnstile that pass **naturally** inside an automated real browser count as passing. Where the tier cannot pass them, the verdict is ❌.
- **"Submission" (internal offers)** = delivering a genuine CV application to the employer. **One-time manual setup** (creating a candidate account by hand, one supervised capture of an authenticated request) is allowed and does not change a tier's verdict.
- **"Reach target URL" (external offers)** = obtaining the external destination URL and GET-loading it. Interacting with or submitting anything at the destination is **out of scope** (destination-side bot walls — sii.pl Turnstile, Sage HR 403 — are noted in the per-board docs but excluded from the table).
- **czyjesteldorado.pl** is a special case: it has no application mechanism of its own; its "external target" is another *job board*, so reaching it and **switching strategy** to that board's flow is in scope (dedicated section below).

## Internal offers (Case A) — automated CV submission, no captcha solving

| Board | No browser (pure HTTP) | Headless browser | Automated real browser (headed, real cookies) | Blocker / note |
|---|---|---|---|---|
| justjoin.it | ❌ | ❌ likely | ⚠️ likely | Server-enforced **Cloudflare Turnstile** on the apply POST (400 identity-verification gate live-verified). Token must be minted on-origin; headless fails, headed Turnstile Managed typically auto-passes. Endpoint + payload fully mapped. |
| nofluffjobs.com | ❌ | ❌ | ⚠️ likely | **reCAPTCHA v3** server-validated on `POST /api/apply` (403 on fake tokens, live-verified); v2 fallback would need solving. Headless additionally blocked by **CloudFront datacenter-IP ban** — headed automation must run on a **residential IP**. |
| theprotocol.it | ❌ | ❌ likely | ⚠️ likely | **reCAPTCHA v3** token minted on-origin (main domain is Cloudflare-challenged) but the submit POST itself goes to captcha-free `apus-api`. Headed: pass CF once → mint v3 → replay POST. Failure degrades to a v2 checkbox = solving = fail. |
| solid.jobs | ❌ | ❌ likely | ⚠️ likely | **reCAPTCHA v3** header (`X-ReCaptcha-Token`, action `jobapplicationapply`) + inferred antiforgery pair. Site itself has no Cloudflare, form SSR-renders anonymously — the captcha is the only wall; v3 in headless scores too low. |
| it.pracuj.pl | ⚠️ conditional yes | ⚠️ conditional yes | ⚠️ conditional yes | **No captcha observed anywhere on pracuj.pl itself.** Wall = mandatory candidate account (one manual signup, email-PIN) + the submit endpoint on `alabama.pracuj.pl` is uncaptured. After **one authenticated capture (~30 min)**, submission is plain HTTP with `_gpauth` session cookies (~1–2 days work). |
| bulldogjob.pl | ⚠️ likely yes | ⚠️ yes | ⚠️ yes | **No captcha on the apply mutation** (`applyCv` has no Turnstile client-side; anonymous probe executed to job-lookup, live-verified). Open question: whether a real-job apply needs a session. If yes: one-time manual account (Turnstile guards only *registration*), then plain multipart POST. One supervised live test settles it (~a day of work). |
| czyjesteldorado.pl | N/A | N/A | N/A | **Case A does not exist** — pure CPC affiliate aggregator, no CV submission endpoint at all. |

Cell key: ✅ verified yes · ⚠️ likely/conditional (unverified final step) · ❌ no · N/A not applicable.

## External offers (Case B) — reaching the target URL, no captcha solving

| Board | No browser (pure HTTP) | Headless browser, no solving | Automated real browser, no solving | How / caveat |
|---|---|---|---|---|
| justjoin.it | ✅ | ✅ | ✅ | `applyUrl` is plain listing data (no board-side gate). Caveat: URL is unvalidated employer free text — parse with a real URL parser (emails-as-URLs observed). |
| nofluffjobs.com | ❌ | ❌ | ✅ likely | Redirect-id issuance (`POST …/redirect`) is **v3-gated and server-validated** (live-verified 403); URL never leaks in data. A real headed browser passes v3 silently and resolves it. Headless also fails the CloudFront IP ban. |
| theprotocol.it | ✅ | ✅ | ✅ | `applyFormUrlSegment` is absolute external URL in the detail response — plain API data, no gate. |
| solid.jobs | ✅ | ✅ | ✅ | `externalPortalApplyLink` in the detail response (≡ `jsonLd.directApply:false`) — plain API data, no gate. |
| it.pracuj.pl | ✅ | ✅ | ✅ | `applying.ats.formUrl` in the detail response (curl_cffi) — plain API data, no gate. (The *login wall* guards applying, not URL knowledge.) |
| bulldogjob.pl | ✅ | ✅ | ✅ | `applyUrl` in the GraphQL listing data — zero extra requests, no gate. Don't fire `applyExternal` — it logs a click-through pointlessly. |
| czyjesteldorado.pl | ⚠️ yes, but billed | ⚠️ yes, but billed | ⚠️ yes, but billed | The `/redirect/<uid>` server action resolves via plain HTTP — **no captcha** (10/10 live, browser UA required; bot-UA gate only affects the interstitial's auto-redirect). But each resolution is an **affiliate-billed click** (`value` 150–250, `currency: PLN` — major-unit reading inferred, see eldorado recon) with 429 backoff (~60 s). Never bulk-resolve; once per genuinely intended application only. |

Reading: on 5 of 7 boards the external target is free API data — Case B routing is fully automatable at zero cost today. nofluffjobs is the single board where even *reaching* the URL requires a real browser; czyjesteldorado is technically trivial but metered.

## czyjesteldorado.pl — reach target + strategy switch (in scope)

1. **Predict the destination for free**: the listing `source` field maps 1:1 to the upstream board (validated: `theprotocol.it`, `nofluffjobs.com`, `SOLID.Jobs`). No billed click needed to know *which board* you'll land on.
2. **Resolve the actual upstream offer URL** via the `/redirect/<uid>` server action (see recon doc for the exact curl) — **once per genuine application intent**, because each call is a billed CPC click and rate-limited. The resolved URL is always the upstream board's *own offer page* — never a direct ATS (10/10 live sample).
3. **Strategy switch**: if the destination host is one of the three upstream boards (expected in 100% of observed cases), route the offer into **that board's** Case A/B flow documented above — eldorado's "external offer" is their "offer":
   - `theprotocol.it` → classify via detail `applyingType`; Case A submission needs headed browser (v3); note this host **403s plain curl**.
   - `nofluffjobs.com` → `apply.option` classification; everything under the NFJ rows applies.
   - `solid.jobs` → `externalPortalApplyLink` classification; everything under the solid rows applies.
   - Any other destination (rare direct-employer sources exist historically, unverified) → treat as generic external hand-off.
4. **Unbilled alternative** to step 2: match the offer on the upstream board by title/company (slugs differ between boards, so no direct URL derivation). Cheaper but mismatch-prone; use only when a paid click is unacceptable and a human confirms the match.
5. **Simplest compliant path**: hand the user the stored `/praca/<id>-<slug>` or `/redirect/<uid>` URL and let the real browser resolve — that click is then genuine. Full unattended submission is out of this host's reach by design.

## What one cheap experiment would settle (per board)

| Board | Open question | Experiment | Unlocks |
|---|---|---|---|
| nofluffjobs.com | Do v3 tokens pass in a headed automated browser, and what are the real Case B destinations? | One Playwright-headed session on a residential IP: mint one `externalApply` token, resolve one redirect | ✅ on both tables; destination classification table |
| bulldogjob.pl | Does `applyCv` succeed anonymously on a real job? | One supervised live apply with a throwaway CV | ✅ pure-HTTP submission — potentially the only board where the entire Case A needs no browser at all |
| it.pracuj.pl | Submit endpoint + payload on `alabama.pracuj.pl` | One authenticated DevTools capture with a real account (~30 min) | ✅ all three tiers |
| justjoin.it / theprotocol.it / solid.jobs | Do Turnstile/v3 auto-pass in a headed automated browser? | One supervised headed-browser apply each | ⚠️ → ✅ in Table 1 |
| czyjesteldorado.pl | None technical | Policy decision only: is a billed CPC click per genuine application acceptable? | — |

## Recommendation (unchanged from per-board docs, consolidated)

1. **Now, zero cost**: persist each board's discriminator from data already scraped — justjoin `applyMethod` (listing), NFJ `apply.option` (detail), theprotocol `applyingType`/`isQuickApply`, solid `externalPortalApplyLink` (detail), pracuj `isOneClickApply` (listing), bulldogjob `internalApplication`+`applyUrl` (GraphQL listing), eldorado `source`. Mark every offer internal vs external; store the external URL where it's free API data.
2. **Submission tier**: no board offers fully headless-free automated submission today. The realistic architecture is a **headed-Playwright harness on a residential IP** (covers NFJ, justjoin, theprotocol, solid after one verified pass each; pracuj after one capture; bulldogjob possibly pure HTTP). External offers stay a human hand-off with the deep link; eldorado delegates to the upstream board's flow.
3. **Effort**: classification ~half a day; headed harness ~1–2 days per board after its one-shot verification; per-ATS external automation deliberately out of scope (≥10 vendors, Polish-ATS-dominated on most boards, international-ATS-dominated on bulldogjob).
