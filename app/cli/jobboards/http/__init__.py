"""Async HTTP machinery shared by board modules — one thread, one event
loop (docs/adr/0001: asyncio + httpx, no multithreading).

Split by concern; the public surface is the HttpClient class plus the
cache TTL constants:

* client         — the run's HTTP client: owns the response cache, the
                   per-host throttle and both transports (plain httpx
                   and curl_cffi Chrome impersonation); constructed by
                   the composition root with the cache repository and
                   injected into the boards (ADR 0007)
* cache          — the SQLite response cache object + the TTL constants
* throttle       — per-host pacing (slot reservation, host-keyed)
* retry          — 429/503 backoff policy shared by both transports
* common         — User-Agent + one-line-per-request console log
* httpx_transport— plain httpx GET/POST JSON helpers (pooled clients)
* cffi_transport — curl_cffi Chrome impersonation for TLS-gated hosts

Both transports pool one long-lived client/session per host (the
TCP/TLS handshake is paid once per run per host, not once per request
— the 1.3 s per-host throttle serializes requests, it doesn't hide the
handshake); `HttpClient.aclose()` closes every pool and must be called
once at run end, after all requests are done (the pipeline's finally
does).
"""
from __future__ import annotations

from .cache import DEFAULT_TTL, LISTINGS_TTL, VOCAB_TTL
from .client import HttpClient

__all__ = [
    "DEFAULT_TTL",
    "HttpClient",
    "LISTINGS_TTL",
    "VOCAB_TTL",
]