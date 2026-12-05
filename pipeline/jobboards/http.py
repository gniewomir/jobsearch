"""Tiny stdlib-only HTTP helpers shared by board modules.

Polite per-host throttle between requests — one thread only (see
docs/adr/0001): each host keeps its own pace, so boards can later be
scraped as concurrent asyncio tasks without pacing against one
another. urllib suffices: none of the boards TLS-fingerprint-gate
the endpoints we use (see docs/hosts/*.md). Transient throttling
(HTTP 429/503) is retried with backoff — bursty multi-query runs
can trip it even under the throttle (observed on czyjesteldorado.pl).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from pipeline.db import HttpCacheRepository, ensure_db

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_REQUEST_DELAY = 1.3  # seconds between consecutive requests to the same host
_RETRIES = 3
_RETRY_DELAYS = (5, 10, 20)  # seconds; Retry-After header wins when numeric

# monotonic timestamp of the last request per host — paces each
# host independently, so concurrent boards (asyncio tasks, per
# docs/adr/0001) never pace-limit one another; traffic to one host
# from several boards is still merged: keyed by hostname, not by
# board.
_last_request_per_host: dict[str, float] = {}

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


def _throttle_host(url: str) -> None:
    """Sleep until `url`'s host may be hit again, then stamp the slot."""
    key = urlsplit(url).hostname or url
    wait = _REQUEST_DELAY - (
        time.monotonic() - _last_request_per_host.get(key, float("-inf"))
    )
    if wait > 0:
        time.sleep(wait)
    _last_request_per_host[key] = time.monotonic()


def _retry_delay(attempt: int, exc: urllib.error.HTTPError) -> float:
    retry_after = exc.headers.get("Retry-After") if exc.headers else None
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


def _request(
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
    _throttle_host(url)
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    for attempt in range(_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
                _log_response(method, url, resp.status)
                if key is not None:
                    _cache_store(key, method, url, resp.status, data)
                return data, resp.headers
        except urllib.error.HTTPError as exc:
            _log_response(method, url, exc.code, exc.read())
            if exc.code not in (429, 503) or attempt == _RETRIES:
                raise
            time.sleep(_retry_delay(attempt, exc))
        except urllib.error.URLError as exc:
            # network-level failure (timeout, DNS, ...) — no status code
            print(f"[http] ERR {method} {url} -> {exc}", flush=True)
            raise


def http_get(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
) -> bytes:
    body, _ = _request(url, headers=headers, timeout=timeout, ttl=ttl)
    return body


def http_get_with_headers(
    url: str, headers: dict | None = None, timeout: int = 30,
):
    """GET returning (body_bytes, response_headers) — for cookie flows.

    Never cached (ttl=0): the response headers (Set-Cookie) are the
    payload and must come from the live server."""
    return _request(url, headers=headers, timeout=timeout, ttl=0)


def http_get_json(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    body, _ = _request(url, headers=headers, timeout=timeout, ttl=ttl)
    return json.loads(body)


def http_post_json(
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
    body, _ = _request(
        url, method="POST", body=json.dumps(payload).encode("utf-8"),
        headers=hdrs, timeout=timeout, ttl=ttl,
    )
    return json.loads(body)


def _cffi_fetch(
    url: str, *, headers: dict, timeout: int,
) -> tuple[int, bytes]:
    """GET via curl_cffi with Chrome TLS impersonation; returns
    (status, body) once a 2xx arrives (after the 429/503 retry policy).

    The import is lazy (module optional while responses stay cached);
    a cache miss without the module installed must not surface as a
    bare ModuleNotFoundError."""
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError as exc:
        raise RuntimeError(
            "curl_cffi is not installed in this interpreter but is "
            f"needed now (TLS-gated fetch: {url}). Run via "
"`uv run python -m pipeline pipeline` (venv has it per "
            "pyproject.toml) "
            "or: pip install curl-cffi"
        ) from exc

    for attempt in range(_RETRIES + 1):
        _throttle_host(url)
        resp = cffi_requests.get(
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
        time.sleep(_RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS) - 1)])


def _cffi_get_cached(
    url: str, headers: dict | None, timeout: int, ttl: float,
) -> bytes:
    """curl_cffi GET honoring the on-disk cache (same policy as _request)."""
    key = _cache_key("GET", url, None) if ttl > 0 else None
    if key is not None:
        cached = _cache_load(key, ttl)
        if cached is not None:
            _log_response("GET", url, cached[0], cache=True)
            return cached[1]
    data = _cffi_fetch(
        url, headers={"User-Agent": USER_AGENT, **(headers or {})},
        timeout=timeout,
    )[1]
    if key is not None:
        _cache_store(key, "GET", url, 200, data)
    return data


def cffi_get_json(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    """GET via curl_cffi with Chrome TLS impersonation, return parsed JSON.

    For TLS-fingerprint-gated endpoints (it.pracuj.pl /offer/{id}/composed;
    also the fallback if theprotocol.it trips its transient Cloudflare-1010
    browser-signature ban on detail fetches). Shares the throttle and
    429/503 retry policy with the urllib helpers above.
    """
    return json.loads(_cffi_get_cached(url, headers, timeout, ttl))


def cffi_get_text(
    url: str, headers: dict | None = None, timeout: int = 30,
    ttl: float = DEFAULT_TTL,
) -> str:
    """curl_cffi GET returning the decoded body as text — for
    Cloudflare-gated HTML pages (it.pracuj.pl SSR slug resolution)."""
    return _cffi_get_cached(url, headers, timeout, ttl).decode(
        "utf-8", "replace"
    )