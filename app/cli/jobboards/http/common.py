"""Bits shared by both transports (httpx, curl_cffi): the browser-like
User-Agent, the shared [http] logger and the one-line-per-request log."""
from __future__ import annotations

from app.log import get_logger

ERROR_BODY_LIMIT = 2000  # chars of an error response dumped to console

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

log = get_logger("http")


def log_response(
    method: str, url: str, status: int,
    error_body: bytes | None = None, *, cache: bool = False,
) -> None:
    marker = "[cache] " if cache else ""
    log.log(f"{marker}{status} {method} {url}")
    if status >= 400 and error_body:
        text = error_body[:ERROR_BODY_LIMIT].decode("utf-8", "replace")
        more = "…" if len(error_body) > ERROR_BODY_LIMIT else ""
        log.error(f"error body: {text}{more}")