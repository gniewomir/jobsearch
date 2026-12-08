"""curl_cffi transport: GETs with Chrome TLS impersonation, for
TLS-fingerprint-gated endpoints (it.pracuj.pl /offer/{id}/composed;
also the fallback if theprotocol.it trips its transient Cloudflare-1010
browser-signature ban on detail fetches).

One long-lived AsyncSession per host (lazy — see _session_for, closed
by aclose() at run end): the handshake is paid once per run per host,
not once per request. discard_cookies=True keeps the session
stateless — its cookie jar stays empty, so requests carry exactly the
headers we pass, the same bytes a fresh session per request would.

The curl_cffi import is lazy (module optional while responses stay
cached); a cache miss without the module installed must not surface
as a bare ModuleNotFoundError — _session_for owns that wrapper.
Shares the cache and the 429/503 retry policy with the httpx
transport. Unlike it, the throttle fires inside the retry loop: each
429/503 retry attempt re-paces against the host slot before hitting it
again — deliberately more conservative for fingerprint-gated endpoints
likelier to be actively watching us.

The transport is an instance (ADR 0007): constructed by the HttpClient
with the shared response cache and throttle, it owns its session pool
for the run — no module state.
"""
from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

from .cache import DEFAULT_TTL, HttpCache, key_for
from .common import USER_AGENT, log_response
from .retry import RETRIES, RETRY_DELAYS
from .throttle import Throttle, host_of

if TYPE_CHECKING:
    from curl_cffi.requests import AsyncSession


class CffiTransport:
    """curl_cffi GETs with Chrome TLS impersonation over pooled sessions.

    Constructed by the HttpClient with the shared cache and throttle;
    the public surface the HttpClient forwards to is
    cffi_get_json / cffi_get_text."""

    def __init__(self, cache: HttpCache, throttle: Throttle) -> None:
        self._cache = cache
        self._throttle = throttle
        # Pooled sessions, one per host, created on first request to
        # that host and closed by aclose() at run end.
        self._sessions: dict[str, "AsyncSession"] = {}

    def _session_for(self, url: str) -> "AsyncSession":
        """The pooled session for url's host, created lazily on first use.

        The curl_cffi import stays lazy (the module is optional while
        responses stay cached); a cache miss without it installed surfaces
        as the readable RuntimeError below, not a bare ModuleNotFoundError.
        discard_cookies=True keeps requests stateless (see module
        docstring) while the connection stays alive."""
        try:
            from curl_cffi.requests import AsyncSession
        except ImportError as exc:
            raise RuntimeError(
                "curl_cffi is not installed in this interpreter but is "
                f"needed now (TLS-gated fetch: {url}). Run via "
                "`uv run python -m app.cli pipeline` (venv has it per "
                "pyproject.toml) "
                "or: pip install curl-cffi"
            ) from exc
        host = host_of(url)
        session = self._sessions.get(host)
        if session is None:
            session = AsyncSession(discard_cookies=True)
            self._sessions[host] = session
        return session

    async def aclose(self) -> None:
        """Close every pooled session. Call once at run end (the
        HttpClient's aclose does), after all requests are done."""
        sessions = list(self._sessions.values())
        self._sessions.clear()
        for session in sessions:
            await session.close()

    async def _cffi_fetch(
        self, url: str, *, headers: dict, timeout: int,
    ) -> tuple[int, bytes]:
        """GET via curl_cffi with Chrome TLS impersonation; returns
        (status, body) once a 2xx arrives (after the 429/503 retry policy).

        The curl_cffi import is lazy (module optional while responses stay
        cached) — _session_for owns the import and its error wrapper."""
        session = self._session_for(url)
        for attempt in range(RETRIES + 1):
            await self._throttle.throttle_host(url)
            resp = await session.get(
                url, headers=headers, timeout=timeout, impersonate="chrome"
            )
            log_response(
                "GET", url, resp.status_code,
                resp.content if resp.status_code >= 400 else None,
            )
            if resp.status_code not in (429, 503):
                resp.raise_for_status()
                return resp.status_code, resp.content
            if attempt == RETRIES:
                resp.raise_for_status()  # final retry failed: surface the error
            await asyncio.sleep(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)])

    async def _cffi_get_cached(
        self, url: str, headers: dict | None, timeout: int, ttl: float,
    ) -> bytes:
        """curl_cffi GET honoring the on-disk cache (same policy as the
        httpx transport)."""
        key = key_for("GET", url, None) if ttl > 0 else None
        if key is not None:
            cached = self._cache.load(key, ttl)
            if cached is not None:
                log_response("GET", url, cached[0], cache=True)
                return cached[1]
        data = (await self._cffi_fetch(
            url, headers={"User-Agent": USER_AGENT, **(headers or {})},
            timeout=timeout,
        ))[1]
        if key is not None:
            self._cache.store(key, "GET", url, 200, data)
        return data

    async def cffi_get_json(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ):
        """GET via curl_cffi with Chrome TLS impersonation, return parsed JSON."""
        return json.loads(await self._cffi_get_cached(url, headers, timeout, ttl))

    async def cffi_get_text(
        self, url: str, headers: dict | None = None, timeout: int = 30,
        ttl: float = DEFAULT_TTL,
    ) -> str:
        """curl_cffi GET returning the decoded body as text — for
        Cloudflare-gated HTML pages (it.pracuj.pl SSR slug resolution)."""
        return (await self._cffi_get_cached(url, headers, timeout, ttl)).decode(
            "utf-8", "replace"
        )