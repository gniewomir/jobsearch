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

The transport is an instance (ADR 0007): constructed by the HttpClient
with the shared response cache and throttle, it owns its client pool
for the run — no module state.

The throttle fires once per call, before the retry loop: a 429/503
retry waits only the backoff, not another host slot. (The cffi
transport re-throttles per attempt instead — see there.)
"""
from __future__ import annotations

import asyncio
import http.cookiejar
import json

import httpx

from .cache import DEFAULT_TTL, HttpCache, key_for
from .common import USER_AGENT, log_response
from .retry import RETRIES, retry_delay
from .throttle import Throttle, host_of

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

    def domain_return_ok(self, cookie, request):
        return False

    def path_return_ok(self, cookie, request):
        return False


class HttpxTransport:
    """Plain httpx GET/POST JSON requests over pooled per-host clients.

    Constructed by the HttpClient with the shared cache and throttle;
    the public surface the HttpClient forwards to is
    get / get_with_headers / get_json / post_json."""

    def __init__(self, cache: HttpCache, throttle: Throttle) -> None:
        self._cache = cache
        self._throttle = throttle
        # Pooled clients, one per host, created on first request to that
        # host and closed by aclose() at run end.
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client_for(self, url: str) -> httpx.AsyncClient:
        """The pooled client for url's host, created lazily on first use."""
        host = host_of(url)
        client = self._clients.get(host)
        if client is None:
            client = httpx.AsyncClient(follow_redirects=True)
            client.cookies.jar.set_policy(_StatelessCookiePolicy())
            self._clients[host] = client
        return client

    async def aclose(self) -> None:
        """Close every pooled client. Call once at run end (the
        HttpClient's aclose does), after all requests are done."""
        clients = list(self._clients.values())
        self._clients.clear()
        for client in clients:
            await client.aclose()

    async def _request(
        self,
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
            cached = self._cache.load(key, ttl)
            if cached is not None:
                status, data = cached
                log_response(method, url, status, cache=True)
                return data, None  # response headers aren't cached
        await self._throttle.throttle_host(url)
        hdrs = {"User-Agent": USER_AGENT}
        if headers:
            hdrs.update(headers)
        for attempt in range(RETRIES + 1):
            try:
                resp = await self._client_for(url).request(
                    method, url, content=body, headers=hdrs, timeout=timeout
                )
            except httpx.TransportError as exc:
                # network-level failure (timeout, DNS, ...) — no status code
                log.error(f"ERR {method} {url} -> {exc}")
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
                self._cache.store(key, method, url, resp.status_code, resp.content)
            return resp.content, resp.headers

    async def get(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ) -> bytes:
        body, _ = await self._request(url, headers=headers, timeout=timeout, ttl=ttl)
        return body

    async def get_with_headers(
        self, url: str, headers: dict | None = None, timeout: int = 30,
    ):
        """GET returning (body_bytes, response_headers) — for cookie flows.

        Never cached (ttl=0): the response headers (Set-Cookie) are the
        payload and must come from the live server."""
        return await self._request(url, headers=headers, timeout=timeout, ttl=0)

    async def get_json(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ):
        body, _ = await self._request(url, headers=headers, timeout=timeout, ttl=ttl)
        return json.loads(body)

    async def post_json(
        self,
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
        body, _ = await self._request(
            url, method="POST", body=json.dumps(payload).encode("utf-8"),
            headers=hdrs, timeout=timeout, ttl=ttl,
        )
        return json.loads(body)