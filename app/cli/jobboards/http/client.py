"""The run's HTTP client — one instance owns the whole request machinery.

Constructed by the composition root with the cache repository (the
response cache lives in the same sqlite database as the offers, ADR
0007) and injected into every board by constructor injection; boards
and vocabulary resolution never touch module-level HTTP state — there
is none. Behind one facade sit two transports: plain httpx, and
curl_cffi Chrome impersonation for TLS-fingerprint-gated endpoints;
both share one response cache and one per-host throttle, so plain and
impersonated requests to the same host still pace against each other
(ADR 0001: one thread, one event loop). aclose() closes both
transports' pools — call once at run end, after all requests are done
(the pipeline's finally does); the cache connection is the caller's,
closed with the run.
"""
from __future__ import annotations

from app.db import HttpCacheRepository

from .cache import DEFAULT_TTL, HttpCache
from .cffi_transport import CffiTransport
from .httpx_transport import HttpxTransport
from .throttle import Throttle

class HttpClient:
    """One HTTP client per run: response cache, per-host pacing, both
    transports. The public surface the boards call:
    get / get_with_headers / get_json / post_json (plain httpx) and
    cffi_get_json / cffi_get_text (curl_cffi Chrome impersonation)."""

    def __init__(self, cache_repository: HttpCacheRepository) -> None:
        # One cache and one throttle shared by both transports — that
        # shared ownership is what merges plain and impersonated
        # traffic to one host into one paced stream.
        self._cache = HttpCache(cache_repository)
        self._throttle = Throttle()
        self._plain = HttpxTransport(self._cache, self._throttle)
        self._impersonated = CffiTransport(self._cache, self._throttle)

    async def get(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ) -> bytes:
        return await self._plain.get(url, headers=headers, timeout=timeout, ttl=ttl)

    async def get_with_headers(
        self, url: str, headers: dict | None = None, timeout: int = 30,
    ):
        """GET returning (body_bytes, response_headers) — for cookie flows.

        Never cached: the response headers (Set-Cookie) are the payload
        and must come from the live server."""
        return await self._plain.get_with_headers(url, headers=headers, timeout=timeout)

    async def get_json(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ):
        return await self._plain.get_json(url, headers=headers, timeout=timeout, ttl=ttl)

    async def post_json(
        self, url: str, payload, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ):
        return await self._plain.post_json(
            url, payload, headers=headers, timeout=timeout, ttl=ttl
        )

    async def cffi_get_json(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ):
        """GET via curl_cffi with Chrome TLS impersonation, parsed JSON."""
        return await self._impersonated.cffi_get_json(
            url, headers=headers, timeout=timeout, ttl=ttl
        )

    async def cffi_get_text(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ) -> str:
        """curl_cffi GET returning decoded text — Cloudflare-gated HTML pages."""
        return await self._impersonated.cffi_get_text(
            url, headers=headers, timeout=timeout, ttl=ttl
        )

    async def aclose(self) -> None:
        """Close both transports' pooled clients/sessions. Call once at
        run end, after all requests are done."""
        await self._impersonated.aclose()
        await self._plain.aclose()