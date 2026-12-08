"""Textual review UI for curated job offers.

Rendering and keybindings only — browse logic lives in
app/tui/state.py (BrowseState). Launch via `tui` or
`./run.sh tui`.

The repository hides offers that fail the current keyword filters
from the unvetted 'found' listing and census (offers.passes_filters,
recomputed by the pipeline after every scrape); curated statuses and
the 'all' view show every row — non-passing offers carry a
'fails current keyword filters' marker there.
"""
from __future__ import annotations

import webbrowser
from contextlib import closing
from datetime import datetime

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Footer, Markdown, Static

from app.config import ensure_config
from app.db import OfferRecord, OfferRepository, OfferStatus, ensure_db
from app.tui.state import BrowseState


class JobSearchTui(App[None]):
    """One-screen offer browser: census header, scrollable detail, footer."""

    CSS = """
    #census {
        dock: top;
        height: 1;
        padding: 0 1;
        background: $accent;
        color: $text;
        text-style: bold;
    }
    #detail {
        height: 1fr;
        padding: 0 1;
    }
    MarkdownH1 {
        content-align: left middle;
        text-style: bold;
    }
    """

    BINDINGS = [
        Binding("f", "set_found", "found"),
        Binding("s", "set_shortlisted", "shortlist"),
        Binding("a", "set_applied", "apply"),
        Binding("r", "set_rejected", "reject"),
        Binding("n", "next_offer", "next"),
        Binding("p", "previous_offer", "prev"),
        Binding("u", "undo", "undo"),
        Binding("t", "cycle_filter", "filter"),
        Binding("q", "quit", "quit"),
    ]

    def __init__(self, state: BrowseState) -> None:
        super().__init__()
        self._state = state
        self._rendered_offer_id: int | None = None

    def compose(self) -> ComposeResult:
        yield Static(id="census")
        with VerticalScroll(id="detail"):
            yield Markdown()
        yield Footer()

    def on_mount(self) -> None:
        self._render()

    def action_set_found(self) -> None:
        self._state.set_status(OfferStatus.FOUND)
        self._render()

    def action_set_shortlisted(self) -> None:
        self._state.set_status(OfferStatus.SHORTLISTED)
        self._render()

    def action_set_applied(self) -> None:
        self._state.set_status(OfferStatus.APPLIED)
        self._render()

    def action_set_rejected(self) -> None:
        self._state.set_status(OfferStatus.REJECTED)
        self._render()

    def action_next_offer(self) -> None:
        self._state.next_offer()
        self._render()

    def action_previous_offer(self) -> None:
        self._state.previous_offer()
        self._render()

    def action_undo(self) -> None:
        self._state.undo()
        self._render()

    def action_cycle_filter(self) -> None:
        self._state.cycle_filter()
        self._render()

    def on_markdown_link_clicked(self, event: Markdown.LinkClicked) -> None:
        webbrowser.open(event.href)

    def _render(self) -> None:
        state = self._state
        self.query_one("#census", Static).update(_census_line(state))
        markdown = self.query_one(Markdown)
        offer = state.current
        if offer is None:
            markdown.update(f"*no offers with status '{state.filter_label}'*")
        else:
            markdown.update(_offer_markdown(offer, state.cursor, len(state.offers)))
        # The detail scroller keeps its position across content swaps;
        # a different offer under the cursor starts at the top again.
        detail = self.query_one("#detail", VerticalScroll)
        if offer is None or offer.id != self._rendered_offer_id:
            detail.scroll_home(animate=False)
        self._rendered_offer_id = offer.id if offer is not None else None


def _census_line(state: BrowseState) -> str:
    """Header line: census segments with the active filter's segment inverted.

    Rich markup in the Static widget — the segment for the active
    status (or the 'filter' label when unfiltered) renders reversed so
    the browse target is visible at a glance.
    """
    segments = []
    for status in OfferStatus:
        segment = f"{status.value}: {state.census[status]}"
        if state.filter is status:
            segment = f"[reverse]{segment}[/reverse]"
        segments.append(segment)
    filter_segment = f"filter: {state.filter_label}"
    if state.filter is None:
        filter_segment = f"[reverse]{filter_segment}[/reverse]"
    return " │ ".join(segments) + f" │ {filter_segment}"


def _offer_markdown(offer: OfferRecord, cursor: int, total: int) -> str:
    """One scrollable markdown document for the current offer."""
    urls = "\n".join(f"- <{url}>" for url in offer.urls) or "- *(none)*"
    stack = ", ".join(offer.technology_stack) or "*(none)*"
    description = offer.description.strip() or "*(no description)*"
    # shown only when the offer fails the current keyword files — the
    # 'all' view is where such offers remain visible (see app/db)
    fails = "" if offer.passes_filters else " · fails current keyword filters"
    # position uppercased for scannability, company name left as the
    # board spelled it
    title = f"{offer.position_name.upper()} — {offer.company_name}"
    return (
        f"# {title}\n\n"
        f"**[{offer.status.value}]** {cursor + 1}/{total} · score {offer.score}"
        f"{fails} · {offer.jobboard_name} · "
        f"published {_age(offer.published_at)} · renewed {_age(offer.renewed_at)}"
        "\n\n"
        f"## urls\n\n{urls}\n\n"
        f"## stack\n\n{stack}\n\n"
        f"## description\n\n{description}\n"
    )


def _age(moment: datetime | None) -> str:
    """Age of a stored moment as e.g. '3d 4h ago', 'unknown' if absent.

    Computed at render time, so it stays fresh as the user browses.
    Board timestamps may be naive or tz-aware — `now` is taken in the
    moment's own tzinfo so the subtraction always pairs like with like.
    Clamped at zero so a clock skew or future-dated post never shows
    a negative age.
    """
    if moment is None:
        return "unknown"
    seconds = max(0, (datetime.now(moment.tzinfo) - moment).total_seconds())
    days, remainder = divmod(int(seconds), 86_400)
    hours, remainder = divmod(remainder, 3_600)
    minutes = remainder // 60
    if days:
        return f"{days}d {hours}h ago"
    if hours:
        return f"{hours}h {minutes}m ago"
    return f"{minutes}m ago"



def main() -> None:
    """Console-script entry: ingest config, open the db and run the TUI.

    The composition root (ADR 0007): config is ingested once here —
    opening the database needs its optional database_path /
    migrations_dir keys (ADR 0007), and a malformed config is fatal
    before the Textual screen ever comes up (ADR 0006)."""
    config = ensure_config()
    with closing(
        ensure_db(config.search.database_path, config.search.migrations_dir)
    ) as conn:
        state = BrowseState(OfferRepository(conn))
        JobSearchTui(state).run()


if __name__ == "__main__":
    main()
