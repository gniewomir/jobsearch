"""Plain-httpx transport: stateless requests, no TLS impersonation.

Requests use a fresh short-lived httpx client per call — stateless
like urllib was (no cookie jar leaking between boards), and
keep-alive pooling would buy nothing under a 1.3 s per-host throttle.

The throttle fires once per call, before the retry loop: a 429/503
retry waits only the backoff, not another host slot. (The cffi
transport re-throttles per attempt instead — see there.)
"""
from __future__ import annotations

import asyncio
import json

import httpx

from .cache import DEFAULT_TTL, key_for, load, store
from .common import USER_AGENT, log_response
from .retry import RETRIES, retry_delay
from .throttle import throttle_host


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
            async with httpx.AsyncClient(
                timeout=timeout, follow_redirects=True
            ) as client:
                resp = await client.request(
                    method, url, content=body, headers=hdrs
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