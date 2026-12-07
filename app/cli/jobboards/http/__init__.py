"""Async HTTP helpers shared by board modules — one thread, one event
loop (docs/adr/0001: asyncio + httpx, no multithreading).

Split by concern; the public surface the boards import
(`from . import http` / `from .http import LISTINGS_TTL, http_get_json`)
is unchanged:

* throttle        — polite per-host pacing (slot reservation, host-keyed)
* cache           — SQLite response cache, DEFAULT_TTL / LISTINGS_TTL
* retry           — 429/503 backoff policy shared by both transports
* common          — User-Agent + one-line-per-request console log
* httpx_transport — plain httpx GET/POST JSON helpers
* cffi_transport  — curl_cffi Chrome impersonation for TLS-gated hosts

Both transports pool one long-lived client/session per host (the
TCP/TLS handshake is paid once per run per host, not once per request
— the 1.3 s per-host throttle serializes requests, it doesn't hide
the handshake); `aclose` closes every pool and must be called once at
run end, after all requests are done (main.py does).
"""
from __future__ import annotations

from . import cffi_transport, httpx_transport
from .cache import DEFAULT_TTL, LISTINGS_TTL, VOCAB_TTL
from .cffi_transport import cffi_get_json, cffi_get_text
from .httpx_transport import (
    http_get,
    http_get_json,
    http_get_with_headers,
    http_post_json,
)

__all__ = [
    "DEFAULT_TTL",
    "LISTINGS_TTL",
    "VOCAB_TTL",
    "aclose",
    "cffi_get_json",
    "cffi_get_text",
    "http_get",
    "http_get_json",
    "http_get_with_headers",
    "http_post_json",
]


async def aclose() -> None:
    """Close every pooled client/session (both transports). Call once
    at run end, after all requests are done."""
    await cffi_transport.aclose()
    await httpx_transport.aclose()