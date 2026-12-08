"""Job board modules — one deep module per board, shared minimal interface.

BOARDS lists every board the consumer should scrape. Each board
receives the canonical search config and the run's HttpClient by
constructor injection (ADR 0007) — the consumer ingests config once
via ensure_config() (ADR 0002, ADR 0006) and builds one client per
run — and generates its queries from the config, issuing requests
only through the injected client.
"""
from .base import JobBoard, JobOffer
from .bulldogjob_pl import BulldogJob
from .czyjesteldorado_pl import CzyJestEldorado
from .it_pracuj_pl import ItPracujPl
from .justjoin_it import JustJoinIt
from .nofluffjobs_com import NoFluffJobs
from .solid_jobs import SolidJobs
from .theprotocol_it import TheProtocolIt

BOARDS = [
    TheProtocolIt,
    JustJoinIt,
    ItPracujPl,
    NoFluffJobs,
    CzyJestEldorado,
    SolidJobs,
    BulldogJob,
]

__all__ = [
    "BOARDS",
    "JobBoard",
    "JobOffer",
]