"""Plain-httpx transport: stateless requests, no TLS impersonation.

One long-lived AsyncClient per host (lazy — see _client_for, closed by
aclose() at run end): the TCP/TLS handshake is paid once per run per
host, not once per request. (The 1.3 s per-host throttle serializes a
host's requests, it doesn't overlap them, so a fresh client per
request paid the handshake serially every time.) Requests stay
stateless as before: the clients' cookie jars store nothing and send
nothing, so no cookie jar leaking between boards. Flows that need
cookies pass them explicitly via the Cookie header, which wins over
the jar anyway — http.cookiejar only adds a jar Cookie header to a
request that has none.

The throttle fires once per call, before the retry loop: a 429/503
retry waits only the backoff, not another host slot. (The cffi
transport re-throttles per attempt instead — see there.)
"""
from __future__ import annotations

import asyncio
import http.cookiejar
import json

import httpx

from .cache import DEFAULT_TTL, key_for, load, store
from .common import USER_AGENT, log_response
from .retry import RETRIES, retry_delay
from .throttle import host_of, throttle_host


class _StatelessCookiePolicy(http.cookiejar.CookiePolicy):
    """Stores nothing, sends nothing: pooled httpx clients issue the
    same bytes a fresh client per request would — no cookie jar
    accumulating between boards (the stateless contract this module
    has always had)."""

    netscape = True
    rfc2965 = False
    hide_cookie2 = True

    def set_ok(self, cookie, request):
        return False

    def return_ok(self, cookie, request):
        return False

    def domain_return_ok(self, domain, request):
        return False

    def path_return_ok(self, path, request):
        return False


# Pooled clients, one per host, created on first request to that host
# and closed by aclose() at run end.
_clients: dict[str, httpx.AsyncClient] = {}


def _client_for(url: str) -> httpx.AsyncClient:
    """The pooled client for url's host, created lazily on first use."""
    host = host_of(url)
    client = _clients.get(host)
    if client is None:
        client = httpx.AsyncClient(follow_redirects=True)
        client.cookies.jar.set_policy(_StatelessCookiePolicy())
        _clients[host] = client
    return client


async def aclose() -> None:
    """Close every pooled client. Call once at run end (main.py),
    after all requests are done."""
    clients = list(_clients.values())
    _clients.clear()
    for client in clients:
        await client.aclose()


async def _request(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict | None = None,
    timeout: int = 30,
    ttl: float = DEFAULT_TTL,
):
    key = key_for(method, url, body) if ttl > 0 else None
    if key is not None:
        cached = load(key, ttl)
        if cached is not None:
            status, data = cached
            log_response(method, url, status, cache=True)
            return data, None  # response headers aren't cached
    await throttle_host(url)
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    for attempt in range(RETRIES + 1):
        try:
            resp = await _client_for(url).request(
                method, url, content=body, headers=hdrs, timeout=timeout
            )
        except httpx.TransportError as exc:
            # network-level failure (timeout, DNS, ...) — no status code
            print(f"[http] ERR {method} {url} -> {exc}", flush=True)
            raise
        if resp.status_code in (429, 503) and attempt < RETRIES:
            log_response(method, url, resp.status_code, resp.content)
            await asyncio.sleep(retry_delay(attempt, resp))
            continue
        log_response(
            method, url, resp.status_code,
            resp.content if resp.status_code >= 400 else None,
        )
        resp.raise_for_status()
        if key is not None:
            store(key, method, url, resp.status_code, resp.content)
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