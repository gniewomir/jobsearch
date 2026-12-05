"""Transient-throttling retry policy, shared by both transports.

Bursty multi-query runs can trip HTTP 429/503 even under the per-host
throttle (observed on czyjesteldorado.pl). RETRIES is the number of
*retries*, not attempts: a request fires at most RETRIES + 1 times.
A numeric Retry-After header wins over the fixed schedule.
"""
from __future__ import annotations

import httpx

RETRIES = 3
RETRY_DELAYS = (5, 10, 20)  # seconds; Retry-After header wins when numeric


def retry_delay(attempt: int, response: httpx.Response) -> float:
    retry_after = response.headers.get("Retry-After")
    if retry_after and retry_after.strip().isdigit():
        return min(float(retry_after), 60.0)
    return float(RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)])