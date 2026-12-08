"""Per-host throttle — the single owner of request pacing.

One thread, one event loop (docs/adr/0001: asyncio + httpx, no
multithreading). Each host keeps its own pace, so boards scraped as
concurrent asyncio tasks never pace against one another; traffic to
one host from several boards is merged: keyed by hostname, not by
board. Both transports (httpx, curl_cffi) route through the same
Throttle instance — that is what keeps plain and impersonated requests
to the same host REQUEST_DELAY apart. `host_of` is the host key they
all share, so the transports' per-host client pools pace against the
same host names the throttle does.

The pacing state is instance-owned (ADR 0007): one Throttle per run,
shared by both transports via the HttpClient, not module state.
"""
from __future__ import annotations

import asyncio
import time
from urllib.parse import urlsplit

REQUEST_DELAY = 1.3  # seconds between consecutive requests to the same host

def host_of(url: str) -> str:
    """Hostname of `url` (the url itself if it parses without one) —
    the key shared by the throttle and both transports' client pools."""
    return urlsplit(url).hostname or url


class Throttle:
    """Per-host request pacing with slot reservation.

    Concurrent tasks *reserve* a slot before sleeping, so overlapping
    requests to one host still land REQUEST_DELAY apart."""

    def __init__(self) -> None:
        # monotonic time when each host may be hit next.
        self._next_slot_per_host: dict[str, float] = {}

    async def throttle_host(self, url: str) -> None:
        """Reserve the next request slot for `url`'s host and sleep until it.

        Slot reservation (not a last-request stamp) is what makes this
        safe under concurrency: each awaiting task gets a distinct slot
        REQUEST_DELAY apart even if several wake at once."""
        key = host_of(url)
        now = time.monotonic()
        slot = max(self._next_slot_per_host.get(key, 0.0), now)
        self._next_slot_per_host[key] = slot + REQUEST_DELAY
        if slot > now:
            await asyncio.sleep(slot - now)