"""Console logging for the whole CLI: one line per event, to stdout.

Replaces the per-module print helpers ([main], [http], [vocab], ...)
with a single stdlib-logging-based package. Module-level log/warn/error
log under the '[cli]' tag; get_logger(name) returns a scoped Logger
exposing the same three methods under a '[name]' prefix, so every
line keeps the '[tag] message' shape the old helpers printed.

Levels: log → INFO, warn → WARNING, error → ERROR; warns color the
whole line yellow and errors red, but only when stdout is a real
terminal (supports_color()) — piped or redirected output never
carries ANSI codes, so `run.sh pipeline | tee log` stays clean.

Sits at the app level (not inside app.cli) as shared infrastructure:
the console handler attaches on first get_logger call, never on
import, so merely importing this package stays silent. Packages that
must not trigger console setup themselves (app/db, which ADR 0003
keeps consumer-free and which the TUI also runs) therefore keep to
plain stdlib `logging.getLogger('db')` — their lines propagate to
the root handler this package installs during CLI runs and render as
'[db] message', while TUI runs (no get_logger ever called) see no
console output at all.
"""
from __future__ import annotations

import logging
import os
import sys

_DEFAULT_TAG = "cli"

# Third-party loggers that emit one INFO line per HTTP request —
# the [http] transport log already covers that, so keep theirs quiet.
_NOISY_INFO_LOGGERS = ("httpx", "httpcore")

_RESET = "\x1b[0m"
# ANSI style per level, applied to the whole line when color is on
# (reset at the line's end, so nothing downstream inherits the color).
# INFO is unstyled: it is the normal case.
_LEVEL_STYLES = {
    logging.WARNING: "\x1b[33m",  # yellow
    logging.ERROR: "\x1b[31m",  # red
}


def supports_color(stream: "object | None" = None) -> bool:
    """True when `stream` (default stdout) may carry ANSI color codes.

    The usual CLI conventions, in precedence order:
    * FORCE_COLOR / CLICOLOR_FORCE '0' — force off even on a terminal
      (the value '0' disables, as in chalk & friends)
    * FORCE_COLOR / CLICOLOR_FORCE set (any other non-empty value) —
      color even when piped, for filters and tee that pass codes on
    * NO_COLOR set (any non-empty value, no-color.org) — never color
    * TERM=dumb — never color
    * otherwise: only when the stream is a real terminal (isatty)"""
    stream = sys.stdout if stream is None else stream
    env = os.environ
    forced = env.get("FORCE_COLOR", "").strip() or env.get("CLICOLOR_FORCE", "").strip()
    if forced:
        return forced != "0"
    if env.get("NO_COLOR", "").strip():
        return False
    if env.get("TERM", "").strip().lower() == "dumb":
        return False
    # Streams without isatty (io.StringIO in tests, replaced stdout)
    # are treated as non-terminals.
    return bool(getattr(stream, "isatty", lambda: False)())


class _PrefixFormatter(logging.Formatter):
    """'[name] message' — the shape the per-module helpers used to
    print, with the whole line colored by level when color is enabled."""

    def __init__(self, color: bool) -> None:
        super().__init__()
        self._color = color

    def format(self, record: logging.LogRecord) -> str:
        line = f"[{record.name}] {record.getMessage()}"
        style = _LEVEL_STYLES.get(record.levelno, "")
        if self._color and style:
            return f"{style}{line}{_RESET}"
        return line


_configured = False


def _configure() -> None:
    """Attach the console handler to the root logger, once, on first use.

    Root goes to INFO so tag-less stdlib loggers (app/db's 'db') are
    heard; the known per-request HTTP loggers above stay at WARNING so
    nothing double-logs. Until this package is imported (CLI runs),
    no handler exists and INFO/WARNING lines from app/db stay silent —
    e.g. the TUI's ensure_db never garbles the Textual screen."""
    global _configured
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_PrefixFormatter(color=supports_color(sys.stdout)))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in _NOISY_INFO_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    _configured = True


class Logger:
    """log/warn/error for one '[name]' prefix."""

    def __init__(self, name: str) -> None:
        self._logger = logging.getLogger(name)

    def log(self, message: str) -> None:
        self._logger.info(message)

    def warn(self, message: str) -> None:
        self._logger.warning(message)

    def error(self, message: str) -> None:
        self._logger.error(message)


def get_logger(name: str) -> Logger:
    """A Logger whose lines are prefixed '[name]'."""
    _configure()
    return Logger(name)


# -- module-level entry points (the '[cli]' tag) --------------------------

_default: Logger | None = None


def _root() -> Logger:
    global _default
    if _default is None:
        _default = get_logger(_DEFAULT_TAG)
    return _default


def log(message: str) -> None:
    _root().log(message)


def warn(message: str) -> None:
    _root().warn(message)


def error(message: str) -> None:
    _root().error(message)