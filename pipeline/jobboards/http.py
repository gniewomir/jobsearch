"""Async HTTP helpers shared by board modules — one thread, one event
loop (docs/adr/0001: asyncio + httpx, no multithreading).

Polite per-host throttle between requests: each host keeps its own
pace, so boards scraped as concurrent asyncio tasks never pace against
one another. Requests use a fresh short-lived httpx client per call —
stateless like urllib was (no cookie jar leaking between boards), and
keep-alive pooling would buy nothing under a 1.3 s per-host throttle.
TLS-fingerprint-gated endpoints (it.pracuj.pl, theprotocol.it detail
fetches) go through curl_cffi's AsyncSession with Chrome impersonation.
Transient throttling (HTTP 429/503) is retried with backoff — bursty
multi-query runs can trip it even under the throttle (observed on
czyjesteldorado.pl).

The SQLite response cache stays synchronous by design (ADR 0001):
writes are always serial and orders of magnitude cheaper than http io.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
from urllib.parse import urlsplit

import httpx

from pipeline.db import HttpCacheRepository, ensure_db

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_REQUEST_DELAY = 1.3  # seconds between consecutive requests to the same host
_RETRIES = 3
_RETRY_DELAYS = (5, 10, 20)  # seconds; Retry-After header wins when numeric

# monotonic time when each host may be hit next. Concurrent tasks
# *reserve* a slot before sleeping, so overlapping requests to one
# host still land _REQUEST_DELAY apart; traffic to one host from
# several boards is merged: keyed by hostname, not by board.
_next_slot_per_host: dict[str, float] = {}

# -- HTTP response cache (SQLite) ---------------------------------------
# Successful responses are cached so repeat runs don't re-fetch what we
# already know (offer details dominate traffic and barely change).
# Keyed by method+url+body only: auth headers (csrf tokens, cookies)
# rotate every run but never change the response. Entries expire after
# their TTL; callers opt out entirely per-request with ttl=0. Cache
# hits skip both the network and the throttle. Only 2xx responses are
# stored. Two TTLs govern the pipeline:
# * DEFAULT_TTL — offer details: offers barely change, two weeks.
# * LISTINGS_TTL — listings: must reflect newly published offers, one
#   hour is the longest staleness the scrape tolerates there.
DEFAULT_TTL = 14 * 24 * 3600.0  # seconds — offer details: two weeks
LISTINGS_TTL = 3600.0  # seconds — listings: one hour

_repository: HttpCacheRepository | None = None


def _cache() -> HttpCacheRepository:
    """Lazily open the cache db — created and migrated on first use."""
    global _repository
    if _repository is None:
        _repository = HttpCacheRepository(ensure_db())
    return _repository


def _cache_key(method: str, url: str, body: bytes | None) -> str:
    digest = hashlib.sha256()
    digest.update(f"{method} {url}\n".encode("utf-8"))
    if body:
        digest.update(body)
    return digest.hexdigest()


def _cache_load(key: str, ttl: float):
    """Return (status, body) for a fresh cache entry, else None.

    Expired entries are deleted on sight. Best-effort — db failures
    never break a run, they just count as a miss."""
    try:
        return _cache().get(key, ttl)
    except sqlite3.Error:
        return None


def _cache_store(key: str, method: str, url: str, status: int, body: bytes) -> None:
    """Persist a response; best-effort — cache failures never break a run."""
    try:
        _cache().put(key, method, url, status, body)
    except sqlite3.Error:
        pass


async def _throttle_host(url: str) -> None:
    """Reserve the next request slot for `url`'s host and sleep until it.

    Slot reservation (not a last-request stamp) is what makes this
    safe under concurrency: each awaiting task gets a distinct slot
    _REQUEST_DELAY apart even if several wake at once."""
    key = urlsplit(url).hostname or url
    now = time.monotonic()
    slot = max(_next_slot_per_host.get(key, 0.0), now)
    _next_slot_per_host[key] = slot + _REQUEST_DELAY
    if slot > now:
        await asyncio.sleep(slot - now)


def _retry_delay(attempt: int, response: httpx.Response) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), 60.0)
    return float(_RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)])


_ERROR_BODY_LIMIT = 2000  # chars of an error response dumped to console


def _log_response(
    method: str, url: str, status: int,
    error_body: bytes | None = None, *, cache: bool = False,
) -> None:
    marker = " [cache]" if cache else ""
    print(f"[http]{marker} {status} {method} {url}", flush=True)
    if status >= 400 and error_body:
        text = error_body[:_ERROR_BODY_LIMIT].decode("utf-8", "replace")
        more = "…" if len(error_body) > _ERROR_BODY_LIMIT else ""
        print(f"[http] error body: {text}{more}", flush=True)


async def _request(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict | None = None,
    timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    key = _cache_key(method, url, body) if ttl > 0 else None
    if key is not None:
        cached = _cache_load(key, ttl)
        if cached is not None:
            status, data = cached
            _log_response(method, url, status, cache=True)
            return data, None  # response headers aren't cached
    await _throttle_host(url)
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    for attempt in range(_RETRIES + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.request(
                    method, url, content=body, headers=hdrs
                )
        except httpx.TransportError as exc:
            # network-level failure (timeout, DNS, ...) — no status code
            print(f"[http] ERR {method} {url} -> {exc}", flush=True)
            raise
        if resp.status_code in (429, 503) and attempt < _RETRIES:
            _log_response(method, url, resp.status_code, resp.content)
            await asyncio.sleep(_retry_delay(attempt, resp))
            continue
        _log_response(
            method, url, resp.status_code,
            resp.content if resp.status_code >= 400 else None,
        )
        resp.raise_for_status()
        if key is not None:
            _cache_store(key, method, url, resp.status_code, resp.content)
        return resp.content, resp.headers


async def http_get(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
) -> bytes:
    body, _ = await _request(url, headers=headers, timeout=timeout, ttl=ttl)
    return body


async def http_get_with_headers(
    url: str, headers: dict | None = None, timeout: int = 30,
):
    """GET returning (body_bytes, response_headers) — for cookie flows.

    Never cached (ttl=0): the response headers (Set-Cookie) are the
    payload and must come from the live server."""
    return await _request(url, headers=headers, timeout=timeout, ttl=0)


async def http_get_json(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    body, _ = await _request(url, headers=headers, timeout=timeout, ttl=ttl)
    return json.loads(body)


async def http_post_json(
    url: str,
    payload,
    headers: dict | None = None,
    timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    """POST a JSON-serialized payload, return parsed JSON response."""
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    body, _ = await _request(
        url, method="POST", body=json.dumps(payload).encode("utf-8"),
        headers=hdrs, timeout=timeout, ttl=ttl,
    )
    return json.loads(body)


async def _cffi_fetch(
    url: str, *, headers: dict, timeout: int,
) -> tuple[int, bytes]:
    """GET via curl_cffi with Chrome TLS impersonation; returns
    (status, body) once a 2xx arrives (after the 429/503 retry policy).

    The import is lazy (module optional while responses stay cached);
    a cache miss without the module installed must not surface as a
    bare ModuleNotFoundError."""
    try:
        from curl_cffi.requests import AsyncSession
    except ImportError as exc:
        raise RuntimeError(
            "curl_cffi is not installed in this interpreter but is "
            f"needed now (TLS-gated fetch: {url}). Run via "
            "`uv run python -m pipeline pipeline` (venv has it per "
            "pyproject.toml) "
            "or: pip install curl-cffi"
        ) from exc

    for attempt in range(_RETRIES + 1):
        await _throttle_host(url)
        async with AsyncSession() as session:
            resp = await session.get(
                url, headers=headers, timeout=timeout, impersonate="chrome"
            )
        _log_response(
            "GET", url, resp.status_code,
            resp.content if resp.status_code >= 400 else None,
        )
        if resp.status_code not in (429, 503):
            resp.raise_for_status()
            return resp.status_code, resp.content
        if attempt == _RETRIES:
            resp.raise_for_status()  # final retry failed: surface the error
        await asyncio.sleep(_RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)])


async def _cffi_get_cached(
    url: str, headers: dict | None, timeout: int, ttl: float,
) -> bytes:
    """curl_cffi GET honoring the on-disk cache (same policy as _request)."""
    key = _cache_key("GET", url, None) if ttl > 0 else None
    if key is not None:
        cached = _cache_load(key, ttl)
        if cached is not None:
            _log_response("GET", url, cached[0], cache=True)
            return cached[1]
    data = (await _cffi_fetch(
        url, headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=timeout,
    ))[1]
    if key is not None:
        _cache_store(key, "GET", url, 200, data)
    return data


async def cffi_get_json(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    """GET via curl_cffi with Chrome TLS impersonation, return parsed JSON.

    For TLS-fingerprint-gated endpoints (it.pracuj.pl /offer/{id}/composed;
    also the fallback if theprotocol.it trips its transient Cloudflare-1010
    browser-signature ban on detail fetches). Shares the throttle and
    429/503 retry policy with the httpx helpers above.
    """
    return json.loads(await _cffi_get_cached(url, headers, timeout, ttl))


async def cffi_get_text(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
) -> str:
    """curl_cffi GET returning the decoded body as text — for
    Cloudflare-gated HTML pages (it.pracuj.pl SSR slug resolution)."""
    return (await _cffi_get_cached(url, headers, timeout, ttl)).decode(
        "utf-8", "replace"
    )