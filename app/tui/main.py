"""Textual review UI for curated job offers.

Rendering and keybindings only — browse logic lives in
app/tui/state.py (BrowseState). Launch via jobsearch-tui or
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

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import Footer, Markdown, Static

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
    """

    BINDINGS = [
        Binding("f", "set_found", "found"),
        Binding("s", "set_shortlisted", "shortlist"),
        Binding("a", "set_applied", "apply"),
        Binding("r", "set_rejected", "reject"),
        Binding("n", "next_offer", "next"),
        Binding("t", "cycle_filter", "filter"),
        Binding("q", "quit", "quit"),
    ]

    def __init__(self, state: BrowseState) -> None:
        super().__init__()
        self._state = state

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

    def action_cycle_filter(self) -> None:
        self._state.cycle_filter()
        self._render()

    def on_markdown_link_clicked(self, event: Markdown.LinkClicked) -> None:
        webbrowser.open(event.href)

    def _render(self) -> None:
        state = self._state
        census = state.census
        self.query_one("#census", Static).update(
            f"found: {census[OfferStatus.FOUND]} │ "
            f"shortlisted: {census[OfferStatus.SHORTLISTED]} │ "
            f"applied: {census[OfferStatus.APPLIED]} │ "
            f"rejected: {census[OfferStatus.REJECTED]}"
            f"      filter: {state.filter_label}"
        )
        markdown = self.query_one(Markdown)
        offer = state.current
        if offer is None:
            markdown.update(f"*no offers with status '{state.filter_label}'*")
        else:
            markdown.update(_offer_markdown(offer, state.cursor, len(state.offers)))


def _offer_markdown(offer: OfferRecord, cursor: int, total: int) -> str:
    """One scrollable markdown document for the current offer."""
    urls = "\n".join(f"- <{url}>" for url in offer.urls) or "- *(none)*"
    stack = ", ".join(offer.technology_stack) or "*(none)*"
    description = offer.description.strip() or "*(no description)*"
    # shown only when the offer fails the current keyword files — the
    # 'all' view is where such offers remain visible (see app/db)
    fails = "" if offer.passes_filters else " · fails current keyword filters"
    return (
        f"# {offer.position_name} — {offer.company_name}\n\n"
        f"**[{offer.status.value}]** {cursor + 1}/{total} · score {offer.score}"
        f"{fails} · {offer.jobboard_name}\n\n"
        f"## urls\n\n{urls}\n\n"
        f"## stack\n\n{stack}\n\n"
        f"## description\n\n{description}\n"
    )


def main() -> None:
    """Console-script entry: open the db and run the TUI."""
    with closing(ensure_db()) as conn:
        state = BrowseState(OfferRepository(conn))
        JobSearchTui(state).run()


if __name__ == "__main__":
    main()
