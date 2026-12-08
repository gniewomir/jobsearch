# czyjesteldorado.pl — application process reconnaissance

Investigation date: **2026-12-08** (live probing with curl). Cross-reference: [docs/scraping/czyjesteldorado.pl.md](../scraping/czyjesteldorado.pl.md) for rendering, listing data shape, and the `/redirect` server-action mechanics.

**Headline: this board has NO application mechanism of its own. 100% of offers are Case B (external redirect). Applying always happens on the upstream source board.**

## How applying is initiated (offer-level apply data)

- The apply entry point is the **"Aplikuj teraz" button on the offer page** `/praca/<id>-<slug>` — a plain `<a href="/redirect/<uid>">Aplikuj teraz</a>` link (two instances, top + bottom of page) [live-verified, offer 496895]. No form POST, no JS apply handler on the offer page.
- The **only `<form>`** on an offer page is the footer **newsletter email subscribe** — apply-irrelevant [live-verified].
- Job objects (listing AND detail payloads) carry exactly **three apply-related fields**: `uid`, `url` (`"/redirect/<uid>"`), `source`. Recursive key-scan found **no** `email`, `applyUrl`, `atsUrl`, `applicationContact` or similar anywhere [live-verified].
- The JobPosting JSON-LD on offer pages has **no application fields** (no `directApply`, no `applicationContact`; `url` points to the internal `/praca` page) [live-verified, offer 496895].

## Case A — board-hosted CV submission: DOES NOT EXIST

- czyjesteldorado.pl **never hosts the application itself**: no CV upload endpoint, no application POST endpoint, no apply form anywhere in the probed surface (offer pages, redirect interstitial JS, login chunk) [live-verified]. The board is a pure CPC affiliate aggregator.
- **No account is needed to apply** — the full apply path (offer page → `/redirect/<uid>` → external site) works fully anonymously, no cookies, no CSRF, no login wall [live-verified: 10 redirects resolved with zero auth].
- A **candidate panel does exist** — "Panel kandydata" at `/panel` + `/panel/login` [live-verified 200] — but it is an application **tracker/overlay, not an application channel**. Live UI strings: *"Kliknięcia „Aplikuj" automatycznie trafiają do Twojego panelu. Ty potwierdzasz wysłane CV i aktualizujesz etapy rekrutacji."* — signed-in users get apply clicks auto-logged as "Do potwierdzenia" (pending) and manually track stages (`Wysłane → Rozmowy → Oferta`). Panel features: saved offers, saved searches/alerts, "Integracje AI" (`/panel/ai`), account settings (`/panel/settings`) [live-verified i18n strings]. No CV storage / 1-click apply exists [inferred from absence of any CV-upload surface + tracker wording].
- Panel auth: register = **"Załóż konto za darmo"**; providers **Google / GitHub / LinkedIn** OAuth + **email** [live-verified: provider labels present on `/panel/login`; `/panel/rejestracja`, `/panel/register` → 404 — registration is in-page]. Exact email mechanism (magic link vs OTP vs password) **not probed** — no account created (hard rule); no `password` strings anywhere in the login HTML, newsletter uses confirmed opt-in links, so magic-link/OTP is likely [inferred].
- **Verdict: Case A is vacuous — 0/150 sampled offers.** Nothing to automate on this host; a candidate account adds only click-tracking, not submission.

## Case B — external redirects (100% of offers)

### Detection (listing level, no detail fetch needed)

- **Every** job object carries `url: "/redirect/<uid>"` — 150/150 live-sampled offers across 30d/newest/relevance listings [live-verified]. There is no Case A, so no discriminator is needed: `url` shape alone classifies the offer as Case B.
- `source` **predicts the destination board 1:1** (validated for all 3 observed sources) — destination domain = `source` domain [live-verified 3/3 sources; rule inferred for unobserved sources].
- **The upstream offer URL is NOT derivable from the job object** — the external path/slug differs from eldorado's `slug` (e.g. 496895: eldorado slug `…rits-center` vs NFJ path `…rits-center-warszawa`). The only ways to get the true apply URL: (a) resolve the `/redirect` server action, or (b) match the offer on the upstream board [live-verified].

### Resolution mechanism [live-verified, action ID unchanged since scraping recon 2026-12-04]

```bash
curl -sS 'https://czyjesteldorado.pl/redirect/<uid>' -X POST \
  -H 'Next-Action: 60b2a3ca4a6007bb1728e1b70f888401a5bd96a779' \
  -H 'Content-Type: text/plain;charset=UTF-8' \
  -H 'Accept: text/x-component' \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  --data-raw '["<uid>",null]'
```

→ `{"ok":true,"data":{"redirectUrl":"<EXTERNAL_URL>","offerId":…,"title":…,"company":…,"source":"<internal_source>","eclid":…,"value":<CPC>,"currency":"PLN"}}`

- Second element of the payload is an optional `ctx` — base64url JSON analytics context (`clickSource`, `pageContext`, `position`, `campaignId`, …) parsed from the `?ctx=` query param; `null` works fine [live-verified + chunk JS verified].
- Interstitial client behavior [live-verified from `/_next/static/chunks/app/redirect/[id]/page-67640ceaff6f81a4.js`]: auto-calls the action after ~2.7 s **only for non-bot userAgents** (UA parsed with a bot detector; bots get a static page and the manual "Przekierowanie nie działa? Kliknij tutaj" link is `pointer-events-none opacity-50`), then `window.location.href = redirectUrl` after a 300 ms beat. **The SSR HTML contains no external URL** — the action is the only source [live-verified].
- `HTTP 429` → "Przekroczono limit żądań." + `retryAfterSeconds` ≈ 60 s [client JS live-verified; 10 spaced calls drew no 429].
- ⚠️ **Every resolution is an affiliate-billed click** (`value` 150–250 + `currency:"PLN"` observed in responses) [live-verified; **unit interpretation inferred**: major units (PLN) assumed from the `value`+`currency` payload convention + recruitment-CPC market plausibility — the groszy reading (1.50–2.50 PLN/click) is not excluded by the data itself (all observed values are round in either unit) and is only weakly implausible on rate grounds. The no-bulk-resolve rule holds under either reading]. Never bulk-resolve — same warning as the scraping doc.

### Destination classification (10 resolved offers, live 2026-12-08)

| listing `source` | action `source` | destination | observed `value` (PLN — unit inferred, see ⚠️ above) | downstream reachability (plain curl GET) |
|---|---|---|---|---|
| `theprotocol.it` (5 offers: 496337, 496396, 496769, 496354, 496338) | `the_protocol2` | `theprotocol.it/szczegoly/praca/…` — the source board's own offer page | 150–180 | **403** (theprotocol bot protection) |
| `nofluffjobs.com` (3: 496895, 496509, 496050) | `no_fluff_jobs` | `nofluffjobs.com/job/…` | 250 | 200 (Angular SSR page, own apply flow) |
| `SOLID.Jobs` (2: 496287, 496456) | `solid_jobs` | `solid.jobs/o/<id>/eldorado` → 301 → `solid.jobs/offer/<id>/<slug>` | 150–200 | 200 (own "Aplikuj" flow) |

- **Destination is ALWAYS the upstream source board's own offer page** — in the 10-offer sample: never a direct ATS (Greenhouse/Lever/Workable/SmartRecruiters/Recruitee/e-recruiter) and never a company careers page [live-verified]. Any further hop (board → ATS / company site) happens **on the upstream board**, outside this board's surface; per hard rule, downstream apply flows were only GET-inspected, never submitted.
- `source` distribution: 30d sample 92/100 `theprotocol.it`, 4 `nofluffjobs.com`, 4 `SOLID.Jobs`; relevance sort p1–2 was NFJ-heavy (48/2). Rare direct-employer sources exist historically (scraping doc saw `source: "Allegro Sp. z o.o."`, job 494678, 2026-12-04) but **none in today's 150-offer sample**; their destinations are unverified [inferred: they also go through `/redirect` — every job object carries the same `url` shape].

## Case A vs B detection at listing level

- **Trivial and detail-free:** `url` starts with `/"/redirect/"` ⇒ Case B. There is no Case A, so classification is a one-line constant. The `source` field additionally predicts *where* the redirect goes (3/3 sources validated).

## Consents & legal requirements

- **No consent checkboxes exist in the apply path** — because there is no apply form on this host [live-verified]. The interstitial/offer pages carry only a GTM consent bootstrap (analytics, `consent` command queue) and the newsletter's double opt-in ("wysłaliśmy link potwierdzający").
- All application-related GDPR/consent burden (CV processing, RODO clause, etc.) lives on the **destination board** and must be handled there.

## Anti-bot / effort notes

- czyjesteldorado.pl itself: plain curl works everywhere; Cloudflare present but inert; the redirect action accepts curl POST with a browser UA [live-verified].
- The interstitial's **bot-UA gate** only disables the browser-side auto-redirect; the action endpoint itself does not check UA [live-verified — curl POSTs succeeded].
- Hard costs of automation: each programmatic resolution (a) **registers a fake paid click** upstream (`value` 150–250, unit inferred PLN) and (b) risks 429 (~60 s backoff). Budget: resolve **at most once per genuinely intended application**, or not at all — the human's browser resolves it naturally when they click.
- Downstream boards diverge: `theprotocol.it` **403s plain curl**; `nofluffjobs.com` and `solid.jobs` return 200 to curl [live-verified]. Automating actual submission means automating three different upstream boards — each needs its own recon (separate missions).

## Automation verdict

- **Case A: nothing to automate** — no board-hosted application exists (0/150).
- **Case B is the only flow.** Feasible today, human-in-the-loop: the project already stores canonical `/praca/<id>-<slug>` URLs; hand the user the offer page (or directly `https://czyjesteldorado.pl/redirect/<uid>`), let the **real browser** do the resolution + forwarding — zero fake clicks, zero endpoint work. Effort: **trivial**.
- Full unattended submission is **blocked at this host's boundary and below**: the external apply URL requires the billed/rate-limited redirect action (or upstream board matching), and the actual application happens on three different upstream boards with their own anti-bot (theprotocol 403s curl). Effort to go further belongs to per-board applying-recon missions for theprotocol.it / nofluffjobs.com / solid.jobs, not to this host.
- If the project later wants to *record* that an application happened: eldorado's own candidate panel does exactly this for logged-in humans, but there is no public API for it and account automation was out of scope (no account created per hard rule).

## Example curl commands

```bash
UA='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

# 1. Offer page — confirm apply button target (anonymous, unbilled)
curl -sS "https://czyjesteldorado.pl/praca/496895-senior-ai-solution-architect-ai-genai-rits-center" -H "$UA" \
  | grep -o 'href="/redirect/[^"]*"Aplikuj teraz'   # → /redirect/1ChpJbVZCrckrdUZXLyk6x

# 2. Resolve the external apply URL — ⚠️ billed CPC click, rate-limited; once per intended application ONLY
curl -sS 'https://czyjesteldorado.pl/redirect/1ChpJbVZCrckrdUZXLyk6x' -X POST \
  -H 'Next-Action: 60b2a3ca4a6007bb1728e1b70f888401a5bd96a779' \
  -H 'Content-Type: text/plain;charset=UTF-8' -H 'Accept: text/x-component' -H "$UA" \
  --data-raw '["1ChpJbVZCrckrdUZXLyk6x",null]'
# → …"redirectUrl":"https://nofluffjobs.com/job/senior-ai-solution-architect-ai-genai-rits-center-warszawa?utm_source=czyjesteldorado&…"…"value":250,"currency":"PLN"

# 3. Candidate panel exists (tracker only; do NOT create accounts in automation)
curl -sS -o /dev/null -w '%{http_code}\n' 'https://czyjesteldorado.pl/panel/login' -H "$UA"   # 200
curl -sS -o /dev/null -w '%{http_code}\n' 'https://czyjesteldorado.pl/panel/rejestracja' -H "$UA"  # 404
```

## Pitfalls (explicit)

1. **Do not bulk-resolve `/redirect`** — affiliate-billed (`value` 150–250/click, unit inferred PLN) + 429 rate limit (~60 s). This is the single most dangerous "automation" on this host. The interstitial bot-UA gate suggests the operator watches for non-human resolution.
2. **Do not synthesize the external URL from `slug`/`source`** — upstream paths differ from eldorado slugs; only the action reveals them.
3. **`source` casing varies** (`SOLID.Jobs` vs internal `solid_jobs`) — the action response carries a *different* normalized source value than the listing field; don't string-match them against each other.
4. **The panel is NOT an apply channel** — tempting UI strings ("aplikacje", "CV", "etapy rekrutacji") all refer to manual tracking of applications made elsewhere.
5. **theprotocol.it 403s plain curl** — if you follow destinations, expect per-board bot protection; NFJ/solid.jobs are curl-friendly today.
