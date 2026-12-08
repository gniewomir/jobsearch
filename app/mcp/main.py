"""MCP server exposing stored job offers to editor agents over stdio.

Launched via `jobsearch-mcp` or `./run.sh mcp`; Cursor registers it
from the project-local .cursor/mcp.json. A curating consumer, on par
with the tui: agents browse offers and change their status (ADR 0008).

stdout belongs to the MCP protocol: diagnostics go to stderr via
stdlib logging, and app/log (whose console handler writes to stdout)
is deliberately never imported here.
"""
from __future__ import annotations

import logging
import sys
from contextlib import closing
from datetime import datetime
from typing import Literal

from mcp.server.mcpserver import MCPServer

from app.config import ensure_config
from app.db import OfferRecord, OfferRepository, OfferStatus, ensure_db

_log = logging.getLogger("mcp")

# The status vocabulary as a tool parameter — schema-visible to the
# agent; mirrors OfferStatus.
StatusParam = Literal["found", "shortlisted", "applied", "rejected"]

# list_offers bounds — summaries are small, a database dump is not
_DEFAULT_LIMIT = 20
_MAX_LIMIT = 100

_INSTRUCTIONS = (
    "Browse and curate job offers scraped by jobsearch. Offers are deduplicated"
    " across job boards, scored by keyword votes (higher = better match) and"
    " carry a user-curated status. Typical flow: call offer_census, then"
    " list_offers, then get_offer for anything worth reading, and set_status"
    " to shortlist / reject / mark applied."
)


def build_server(repo: OfferRepository) -> MCPServer:
    """Wire the tools over one repository.

    The composition root calls this with the real database, tests with
    a disposable copy — tools close over the repository and stay thin:
    they map straight onto repository methods and re-serialize records.

    Tools are async on purpose: the SDK would run sync tools in worker
    threads, but a sqlite connection is bound to its creating thread —
    async tools run on the server's one event-loop thread (the same
    one that opened the connection), keeping database access
    single-threaded (the ADR 0001 discipline). Queries against the
    local database take milliseconds, so brief blocking of the loop
    is the right trade.
    """
    server = MCPServer(name="jobsearch", instructions=_INSTRUCTIONS)

    @server.tool()
    async def offer_census() -> dict[str, int]:
        """Count stored job offers per status (found / shortlisted / applied / rejected).

        'found' counts only offers that still pass the current keyword
        filters — it is the number of offers left to vet. Every other
        status counts all its rows.
        """
        return {status.value: count for status, count in repo.count_by_status().items()}

    @server.tool()
    async def list_offers(
        status: StatusParam | None = None, limit: int = _DEFAULT_LIMIT
    ) -> list[dict]:
        """Browse stored job offers, highest score first, as compact summaries
        (position, company, score, jobboard, dates, stack, urls — no
        descriptions; fetch single offers in full with get_offer).

        Omit status to list every offer regardless of status; status
        'found' lists only offers that still pass the current keyword
        filters (the to-vet queue). Scores come from keyword votes;
        higher is a better match.
        """
        bounded = max(1, min(limit, _MAX_LIMIT))
        records = repo.list(OfferStatus(status) if status else None)
        return [_summary(record) for record in records[:bounded]]

    @server.tool()
    async def get_offer(offer_id: int) -> dict:
        """One offer in full by its numeric id (as returned by list_offers):
        the whole job description in markdown, all urls the offer was
        encountered under, the technology stack, score and dates.

        Errors when no offer has this id.
        """
        record = repo.get(offer_id)
        if record is None:
            raise ValueError(f"no offer with id {offer_id}")
        return _full(record)

    @server.tool()
    async def set_status(offer_id: int, status: StatusParam) -> dict:
        """Change an offer's status — shortlist it, reject it, mark it applied,
        or move it back to found. The same curation the tui performs,
        persisted immediately. Returns the updated offer summary.

        Errors when no offer has this id.
        """
        record = repo.get(offer_id)
        if record is None:
            raise ValueError(f"no offer with id {offer_id}")
        new = OfferStatus(status)
        repo.set_status(offer_id, new)
        _log.info(
            f"offer {offer_id} ({record.position_name} @ {record.company_name})"
            f" -> {new.value}"
        )
        summary = _summary(record)
        summary["status"] = new.value
        return summary

    return server


def _summary(record: OfferRecord) -> dict:
    """Compact listing entry — everything vetting decisions need, minus the
    description (listings stay small; only get_offer serves the text)."""
    return {
        "id": record.id,
        "position": record.position_name,
        "company": record.company_name,
        "status": record.status.value,
        "score": record.score,
        "jobboard": record.jobboard_name,
        "published_at": _iso(record.published_at),
        "renewed_at": _iso(record.renewed_at),
        "technology_stack": record.technology_stack,
        "urls": record.urls,
        "passes_filters": record.passes_filters,
    }


def _full(record: OfferRecord) -> dict:
    """Summary plus the full description — the one tool response that can be large."""
    return _summary(record) | {"description": record.description}


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


def main() -> None:
    """Console-script entry: ingest config, open the db, serve tools over stdio.

    The composition root (ADR 0007): config is ingested once here —
    opening the database needs its optional database_path /
    migrations_dir keys, and a malformed config is fatal before the
    protocol handshake. stdout belongs to the protocol, so logging
    goes to stderr; app/log's stdout console handler is never
    installed (app/db's plain stdlib loggers propagate here instead).
    """
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="[%(name)s] %(message)s"
    )
    config = ensure_config()
    with closing(
        ensure_db(config.search.database_path, config.search.migrations_dir)
    ) as conn:
        build_server(OfferRepository(conn)).run()  # stdio transport


if __name__ == "__main__":
    main()