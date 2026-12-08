"""Per-board vocabulary resolution (ADR 0002).

Fetches each board's technology / city dictionaries through the run's
injected HTTP client (responses cached under VOCAB_TTL). Resolution
contract: a canonical tech or city maps to the board-side value, or
None (the board skips that tech with a warning). Vocabulary fetch
failures warn and proceed unvalidated — a transient board outage must
never hard-fail a run.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.log import get_logger

from .http import VOCAB_TTL

if TYPE_CHECKING:
    from .http import HttpClient

log = get_logger("vocab")

# -- helpers --------------------------------------------------------------

def _fold(value: str) -> str:
    """Case- and whitespace-folded key for dictionary lookups."""
    return " ".join(value.casefold().split())


def _lookup(table: dict[str, str], name: str) -> str | None:
    """Case-insensitive lookup; also tries hyphen↔space variants."""
    key = _fold(name)
    if key in table:
        return table[key]
    alt = _fold(name.replace("-", " "))
    if alt in table:
        return table[alt]
    alt = _fold(name.replace(" ", "-"))
    if alt in table:
        return table[alt]
    return None


@dataclass
class BoardVocab:
    """Resolved dictionaries for one board. Empty tables mean the
    fetch failed and resolution falls through (warn + proceed)."""

    host: str
    # folded canonical name -> board-side value to send in queries
    technologies: dict[str, str] = field(default_factory=dict)
    # folded canonical city -> board-side city value
    cities: dict[str, str] = field(default_factory=dict)
    # pracuj only: folded tech name -> itth id (as string for uniformity)
    tech_ids: dict[str, str] = field(default_factory=dict)
    loaded: bool = False

    def resolve_tech(self, name: str) -> str | None:
        if not self.loaded or not self.technologies:
            return name  # unvalidated pass-through
        return _lookup(self.technologies, name)

    def resolve_tech_id(self, name: str) -> str | None:
        if not self.loaded or not self.tech_ids:
            return None
        return _lookup(self.tech_ids, name)

    def resolve_city(self, name: str) -> str | None:
        if not self.loaded or not self.cities:
            return name  # unvalidated pass-through
        return _lookup(self.cities, name)


# -- per-board fetchers ---------------------------------------------------

async def _theprotocol(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="theprotocol.it")
    try:
        techs = await client.get_json(
            "https://apus-api.theprotocol.it/dictionary/technologies",
            ttl=VOCAB_TTL,
        )
        table: dict[str, str] = {}
        for entry in techs if isinstance(techs, list) else []:
            name = entry.get("name") if isinstance(entry, dict) else None
            if isinstance(name, str) and name.strip():
                table[_fold(name)] = name
        vocab.technologies = table
        # cities are an open dictionary — accept the config city as-is;
        # theprotocol's API resolves display names and urlNames equally.
        vocab.cities = {_fold("kraków"): "krakow", _fold("krakow"): "krakow"}
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001 — warn + proceed
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
    return vocab


async def _justjoin(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="justjoin.it")
    try:
        # categories sitemap: <loc>.../job-offers/.../{category}</loc>
        # follow redirects (public.justjoin.com CDN)
        xml = (await client.get(
            "https://justjoin.it/sitemaps/categories.xml",
            ttl=VOCAB_TTL,
        )).decode("utf-8", errors="replace")
        cats = re.findall(
            r"/job-offers/(?:[^/<]+/)?([a-z0-9-]+)</loc>", xml, flags=re.I
        )
        # also bare /job-offers/{category}
        cats += re.findall(
            r"/job-offers/([a-z0-9-]+)</loc>", xml, flags=re.I
        )
        # map common display names onto category slugs. TypeScript has no
        # dedicated category on justjoin — leave it out so resolve_tech
        # returns None and the board skips it with a warning.
        table: dict[str, str] = {}
        aliases = {
            "javascript": "javascript",
            "php": "php",
            "python": "python",
            "java": "java",
            "go": "go",
            "golang": "go",
            ".net": "net",
            "net": "net",
            "c": "c",
            "c++": "c",
            "devops": "devops",
            "scala": "scala",
            "ruby": "ruby",
            "ai": "ai",
            "data": "data",
            "mobile": "mobile",
            "testing": "testing",
            "security": "security",
            "admin": "admin",
            "analytics": "analytics",
            "architecture": "architecture",
            "erp": "erp",
            "game": "game",
            "other": "other",
            "pm": "pm",
            "support": "support",
            "ux": "ux",
        }
        live = {c.lower() for c in cats}
        for name, slug in aliases.items():
            if slug in live or not live:
                table[_fold(name)] = slug
        if "typescript" in live:
            table[_fold("typescript")] = "typescript"
        for slug in live:
            table.setdefault(_fold(slug), slug)
        vocab.technologies = table
        vocab.cities = {}  # accent-tolerant; pass canonical name through
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        # Hardcoded fallback for the common techs (no TypeScript).
        vocab.technologies = {
            _fold("javascript"): "javascript",
            _fold("php"): "php",
            _fold("python"): "python",
        }
        vocab.loaded = True
    return vocab


_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.S,
)


async def _pracuj(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="it.pracuj.pl")
    try:
        # Facet table: [{type:'itth', items:[{key, value:count}, ...]}]
        facet = await client.get_json(
            "https://massachusetts.pracuj.pl/jobOffers/listing/count/grouped"
            "?groupBy=itth&pn=1&rop=50&iwhpl=true&subservice=1",
            ttl=VOCAB_TTL,
        )
        live_ids = set()
        groups = facet if isinstance(facet, list) else (
            facet.get("groupedOffersCounts") or facet.get("groups")
            or facet.get("itth") or []
            if isinstance(facet, dict) else []
        )
        for group in groups:
            if not isinstance(group, dict):
                continue
            items = group.get("items") or [group]
            for item in items:
                if isinstance(item, dict):
                    code = item.get("key") or item.get("code") or item.get("id")
                    if code is not None:
                        live_ids.add(str(code))
        # Name dictionary from any listing page's __NEXT_DATA__.
        html = await client.cffi_get_text(
            "https://it.pracuj.pl/praca?pn=1",
        )
        match = _NEXT_DATA_RE.search(html)
        name_by_code: dict[str, str] = {}
        if match:
            data = json.loads(match.group(1))
            queries = (
                data.get("props", {})
                .get("pageProps", {})
                .get("dehydratedState", {})
                .get("queries", [])
            )
            for query in queries:
                qkey = query.get("queryKey") or query.get("queryHash")
                state = (query.get("state") or {}).get("data")
                # dictionary query: ["dictionary", "itTechnologies"]
                if isinstance(qkey, list) and len(qkey) >= 2:
                    if qkey[0] == "dictionary" and qkey[1] == "itTechnologies":
                        for entry in state or []:
                            if isinstance(entry, dict) and entry.get("code") is not None:
                                name_by_code[str(entry["code"])] = entry.get("name") or ""
                elif isinstance(qkey, str):
                    try:
                        parts = json.loads(qkey)
                    except (TypeError, ValueError):
                        continue
                    if (
                        isinstance(parts, list)
                        and len(parts) >= 2
                        and parts[0] == "dictionary"
                        and parts[1] == "itTechnologies"
                    ):
                        for entry in state or []:
                            if isinstance(entry, dict) and entry.get("code") is not None:
                                name_by_code[str(entry["code"])] = entry.get("name") or ""
        # Prefer live facet ids; fall back to the full dictionary.
        ids = live_ids or set(name_by_code)
        tech_ids: dict[str, str] = {}
        technologies: dict[str, str] = {}
        for code in ids:
            name = name_by_code.get(code) or ""
            if not name:
                continue
            tech_ids[_fold(name)] = code
            technologies[_fold(name)] = name
        # Well-known aliases used by the previous search.txt
        for alias, target in (
            ("javascript", "JavaScript"),
            ("typescript", "TypeScript"),
            ("php", "PHP"),
            ("python", "Python"),
        ):
            if _fold(target) in tech_ids:
                tech_ids.setdefault(_fold(alias), tech_ids[_fold(target)])
                technologies.setdefault(_fold(alias), technologies[_fold(target)])
        vocab.tech_ids = tech_ids
        vocab.technologies = technologies
        vocab.cities = {}  # pass display name through
        vocab.loaded = True
        if not tech_ids:
            log.warn(f"[{vocab.host}] itTechnologies dictionary empty; tech id resolution unavailable")
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        # Hardcoded fallback from the previous search.txt itth ids.
        vocab.tech_ids = {
            _fold("javascript"): "33",
            _fold("typescript"): "42",
            _fold("php"): "40",
            _fold("python"): "37",
        }
        vocab.technologies = {
            _fold("javascript"): "JavaScript",
            _fold("typescript"): "TypeScript",
            _fold("php"): "PHP",
            _fold("python"): "Python",
        }
        vocab.loaded = True
    return vocab


async def _nofluffjobs(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="nofluffjobs.com")
    try:
        techs = await client.get_json(
            "https://nofluffjobs.com/api/technologies",
            ttl=VOCAB_TTL,
        )
        table: dict[str, str] = {}
        entries = techs if isinstance(techs, list) else (
            techs.get("technologies") or techs.get("items") or []
            if isinstance(techs, dict) else []
        )
        for entry in entries:
            if isinstance(entry, str):
                table[_fold(entry)] = entry
            elif isinstance(entry, dict):
                name = entry.get("name") or entry.get("value") or entry.get("label")
                if isinstance(name, str) and name.strip():
                    table[_fold(name)] = name
        config = await client.get_json(
            "https://nofluffjobs.com/api/joboffers/autocomplete/config",
            ttl=VOCAB_TTL,
        )
        cities: dict[str, str] = {}
        city_entries = (
            config.get("cities") or config.get("city") or []
            if isinstance(config, dict) else []
        )
        for entry in city_entries:
            if isinstance(entry, str):
                cities[_fold(entry)] = entry
            elif isinstance(entry, dict):
                # prefer slug/urlName for rawSearch city=
                slug = (
                    entry.get("url") or entry.get("slug")
                    or entry.get("value") or entry.get("name")
                )
                label = entry.get("name") or entry.get("label") or slug
                if isinstance(slug, str) and slug.strip():
                    cities[_fold(label)] = slug
                    cities[_fold(slug)] = slug
        # remote / hybrid are pseudo-cities
        cities[_fold("remote")] = "remote"
        cities[_fold("hybrid")] = "hybrid"
        vocab.technologies = table
        vocab.cities = cities
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        vocab.technologies = {
            _fold(n): n for n in ("JavaScript", "TypeScript", "PHP", "Python")
        }
        vocab.cities = {
            _fold("kraków"): "krakow",
            _fold("krakow"): "krakow",
            _fold("remote"): "remote",
        }
        vocab.loaded = True
    return vocab


async def _eldorado(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="czyjesteldorado.pl")
    try:
        html = (await client.get(
            "https://czyjesteldorado.pl/search?postedWithin=7d&sort=newest&page=1",
            ttl=VOCAB_TTL,
        )).decode("utf-8", errors="replace")
        # Pull facets from the flight payload: "facets":{...}
        # Prefer tag/city facet values as exact query values.
        payload = "".join(
            json.loads(m)[1]
            for m in re.findall(
                r"self\.__next_f\.push\((\[.*?\])\)</script>", html, re.S
            )
            if len(json.loads(m)) > 1 and isinstance(json.loads(m)[1], str)
        )
        match = re.search(r'"facets":(\{.*?\})\s*[,}]', payload)
        technologies: dict[str, str] = {}
        cities: dict[str, str] = {}
        if match:
            # brace-match the facets object (naive is fine for this blob)
            start = match.start(1)
            depth = 0
            end = start
            for i, ch in enumerate(payload[start:], start):
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            facets = json.loads(payload[start:end])
            for entry in facets.get("tag") or facets.get("tags") or []:
                value = entry.get("value") if isinstance(entry, dict) else entry
                if isinstance(value, str) and value.strip():
                    technologies[_fold(value)] = value
            for entry in facets.get("city") or facets.get("cities") or []:
                value = entry.get("value") if isinstance(entry, dict) else entry
                if isinstance(value, str) and value.strip():
                    cities[_fold(value)] = value
        vocab.technologies = technologies
        vocab.cities = cities
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        vocab.technologies = {
            _fold(n): n for n in ("JavaScript", "TypeScript", "PHP", "Python")
        }
        vocab.cities = {_fold("kraków"): "Kraków", _fold("krakow"): "Kraków"}
        vocab.loaded = True
    return vocab


async def _solid(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="solid.jobs")
    try:
        listing = await client.get_json(
            "https://solid.jobs/api/offers?division=it",
            headers={"Accept": "application/vnd.solidjobs.jobofferlist+json"},
            ttl=VOCAB_TTL,
        )
        technologies: dict[str, str] = {}
        cities: dict[str, str] = {}
        for offer in listing if isinstance(listing, list) else []:
            sub = offer.get("subCategory")
            if isinstance(sub, str) and sub.strip():
                technologies[_fold(sub)] = sub
            city = offer.get("companyCity")
            if isinstance(city, str) and city.strip():
                cities[_fold(city)] = city
        vocab.technologies = technologies
        vocab.cities = cities
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        vocab.technologies = {
            _fold(n): n for n in ("JavaScript", "TypeScript", "PHP", "Python")
        }
        vocab.cities = {_fold("kraków"): "Kraków", _fold("krakow"): "Kraków"}
        vocab.loaded = True
    return vocab


async def _bulldog(client: "HttpClient") -> BoardVocab:
    vocab = BoardVocab(host="bulldogjob.pl")
    try:
        # skills are a hidden taxonomy — accept config names as-is
        # (case-insensitive). Cities from jobsLocations on any listing.
        html = (await client.get(
            "https://bulldogjob.pl/companies/jobs/s/city,Remote/order,published,desc",
            ttl=VOCAB_TTL,
        )).decode("utf-8", errors="replace")
        match = _NEXT_DATA_RE.search(html)
        cities: dict[str, str] = {_fold("remote"): "Remote"}
        if match:
            data = json.loads(match.group(1))
            locations = (
                data.get("props", {})
                .get("pageProps", {})
                .get("jobsLocations")
                or []
            )
            for entry in locations:
                if isinstance(entry, str):
                    cities[_fold(entry)] = entry
                elif isinstance(entry, dict):
                    value = entry.get("value") or entry.get("name") or entry.get("label")
                    if isinstance(value, str) and value.strip():
                        cities[_fold(value)] = value
        vocab.cities = cities
        vocab.technologies = {}  # pass through; 0-result signals bad skills
        vocab.loaded = True
    except Exception as exc:  # noqa: BLE001
        log.warn(f"[{vocab.host}] vocabulary fetch failed ({exc}); proceeding unvalidated")
        vocab.cities = {
            _fold("kraków"): "Kraków",
            _fold("krakow"): "Kraków",
            _fold("remote"): "Remote",
        }
        vocab.loaded = True
    return vocab


# -- public API -----------------------------------------------------------

_cache: dict[str, BoardVocab] = {}


async def for_host(host: str, client: "HttpClient") -> BoardVocab:
    """Return (and cache) the vocabulary for `host`, fetched through the
    run's injected HTTP client."""
    if host in _cache:
        return _cache[host]
    loaders = {
        "theprotocol.it": _theprotocol,
        "justjoin.it": _justjoin,
        "it.pracuj.pl": _pracuj,
        "nofluffjobs.com": _nofluffjobs,
        "czyjesteldorado.pl": _eldorado,
        "solid.jobs": _solid,
        "bulldogjob.pl": _bulldog,
    }
    loader = loaders.get(host)
    if loader is None:
        vocab = BoardVocab(host=host, loaded=False)
    else:
        vocab = await loader(client)
    _cache[host] = vocab
    return vocab


def warn_skip(host: str, kind: str, value: str) -> None:
    """Loud skip — a config value this board cannot express."""
    log.warn(f"[{host}] skipping {kind} {value!r} (unmappable on this board)")
