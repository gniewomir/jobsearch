"""Headless browse state for the offer review TUI.

Owns the active filter, the score-sorted offer list, and the cursor.
All OfferRepository calls go through here — the Textual layer
(app/tui/main.py) must not touch the repository. No Textual imports.

The 'found' listing and census count only offers that still pass the
current keyword filters (offers.passes_filters, refreshed by the
pipeline after every scrape) — the repository decides, this state
only navigates its results. Curated statuses and the 'all' view show
every row.
"""
from __future__ import annotations

from app.db import OfferRecord, OfferRepository, OfferStatus

# Cycle order for the filter action: statuses then unfiltered "all".
FILTERS: tuple[OfferStatus | None, ...] = (
    OfferStatus.FOUND,
    OfferStatus.SHORTLISTED,
    OfferStatus.APPLIED,
    OfferStatus.REJECTED,
    None,
)


class BrowseState:
    """Filter + cursor over offers; repository is the only I/O."""

    # Cap so a long session can't grow the history without bound;
    # deep history is worthless, the recent mistakes are what gets
    # undone by reflex.
    HISTORY_LIMIT = 100

    def __init__(self, repository: OfferRepository) -> None:
        self._repository = repository
        self._filter_index = 0
        self.offers: list[OfferRecord] = []
        self.cursor = 0
        self.census: dict[OfferStatus, int] = dict.fromkeys(OfferStatus, 0)
        self._history: list[tuple[int, OfferStatus, int]] = []
        self.refresh()

    @property
    def filter(self) -> OfferStatus | None:
        """Active status filter; None means all statuses."""
        return FILTERS[self._filter_index]

    @property
    def filter_label(self) -> str:
        """Human label for the active filter ('all' when unfiltered)."""
        return "all" if self.filter is None else self.filter.value

    @property
    def current(self) -> OfferRecord | None:
        """Offer under the cursor, or None when the filtered list is empty."""
        if not self.offers:
            return None
        return self.offers[self.cursor]

    def refresh(self) -> None:
        """Re-query the filtered list and the live status census."""
        self.offers = self._repository.list(self.filter)
        self.census = self._repository.count_by_status()
        if self.cursor >= len(self.offers):
            self.cursor = 0

    def set_status(self, status: OfferStatus) -> None:
        """Persist a status change on the current offer, then advance.

        Under a status filter the changed offer leaves the list, so the
        offer that slides into the same cursor index *is* the next one
        (cursor stays; wrap to 0 if it was the last). Under filter=all
        the offer stays in place with its new status, so the cursor
        advances by one (wrapping).
        """
        offer = self.current
        if offer is None or offer.id is None:
            return
        self._history.append((offer.id, offer.status, self._filter_index))
        del self._history[: -self.HISTORY_LIMIT]
        self._repository.set_status(offer.id, status)
        if self.filter is None:
            self.refresh()
            if self.offers:
                self.cursor = (self.cursor + 1) % len(self.offers)
        else:
            # Keep the cursor index so the next offer slides into place.
            previous = self.cursor
            self.refresh()
            if self.offers and previous >= len(self.offers):
                self.cursor = 0
            else:
                self.cursor = previous if self.offers else 0

    def next_offer(self) -> None:
        """Advance to the next offer under the active filter, wrapping.

        No status change and no re-query — just moves the cursor.
        """
        if self.offers:
            self.cursor = (self.cursor + 1) % len(self.offers)

    def previous_offer(self) -> None:
        """Step back to the previous offer under the active filter, wrapping.

        Mirror of `next_offer` — pure cursor move, nothing recorded.
        """
        if self.offers:
            self.cursor = (self.cursor - 1) % len(self.offers)

    def cycle_filter(self) -> None:
        """Advance to the next filter in FILTERS; cursor resets to 0."""
        self._filter_index = (self._filter_index + 1) % len(FILTERS)
        self.cursor = 0
        self.refresh()

    def undo(self) -> None:
        """Reverse the most recent status change, if any.

        Only curation is reversible — navigation (`next_offer`,
        `cycle_filter`) is free to redo by hand, so it records nothing.
        One press per status change, most recent first. A restore also
        reactivates the filter that was live at the time (the changed
        offer may no longer be visible under the current one) and
        points the cursor back at the offer, wherever it sits in the
        re-queried list.
        """
        if not self._history:
            return
        offer_id, old_status, filter_index = self._history.pop()
        self._filter_index = filter_index
        self._repository.set_status(offer_id, old_status)
        self.refresh()
        self.cursor = next(
            (
                index
                for index, offer in enumerate(self.offers)
                if offer.id == offer_id
            ),
            self.cursor,
        )