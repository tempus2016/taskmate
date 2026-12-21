"""Handover notes mixin for TaskMateCoordinator.

On a chore that passes between children (a rotation, or first-come) the
child finishing it can leave one short note for whoever has it next: "Bin
bag roll is empty, ask Dad for more." It is a per-chore switch, off by
default.

A chore carries one note at a time, in ``storage["handover_notes"]``. A new
note replaces it. When a different child completes the chore without
writing one the note has been read and acted on, so it goes; the writer
completing the chore again themselves leaves it for the next child. A
parent can remove it at any time.

The text is typed by a child and shown to another child and to parents, so
it is flattened to one plain line and cut to length on the server
(``clean_handover_note``), whatever the caller sent.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.util import dt as dt_util

from .const import HANDOVER_ASSIGNMENT_MODES
from .errors import TaskMateError
from .models import clean_handover_note

_LOGGER = logging.getLogger(__name__)


def chore_hands_over(chore) -> bool:
    """True when ``chore`` has handover notes on and really passes between children.

    The switch alone is not enough: a chore later changed to "everyone", or
    made a teamwork chore, has nobody "next", so the feature goes quiet
    rather than showing a note to the child who wrote it.
    """
    if getattr(chore, "handover_notes", False) is not True:
        return False
    if getattr(chore, "assignment_mode", "everyone") not in HANDOVER_ASSIGNMENT_MODES:
        return False
    return not int(getattr(chore, "team_size", 0) or 0)


class HandoverMixin:
    """The one note a chore carries from the child who finished it to the next."""

    def handover_note_for(self, chore) -> dict[str, Any] | None:
        """The live note on ``chore``: ``{"text", "from", "at"}``, or None.

        None as well when the chore no longer hands over, or the child who
        wrote the note is gone.
        """
        if not chore_hands_over(chore):
            return None
        note = self.storage.get_handover_note(chore.id)
        if not note:
            return None
        text = clean_handover_note(note.get("text"))
        author = str(note.get("from") or "")
        if not text or self.get_child(author) is None:
            return None
        return {"text": text, "from": author, "at": str(note.get("at") or "")}

    def handover_notes_state(self) -> list[dict[str, Any]]:
        """Every live note, newest first, for the admin panel."""
        out = []
        for chore in self.storage.get_chores():
            note = self.handover_note_for(chore)
            if note:
                out.append({"chore_id": chore.id, **note})
        out.sort(key=lambda n: n["at"], reverse=True)
        return out

    def _handover_on_completion(self, chore, completion) -> None:
        """Keep, replace or clear ``chore``'s note for a recorded completion.

        ``completion.handover_note`` is already cleaned (and empty on a chore
        that doesn't hand over). The caller saves.
        """
        if not chore_hands_over(chore):
            return
        if completion.handover_note:
            self.storage.set_handover_note(
                chore.id,
                {
                    "text": completion.handover_note,
                    "from": completion.child_id,
                    "at": dt_util.now().isoformat(),
                    "completion_id": completion.id,
                },
            )
            return
        current = self.storage.get_handover_note(chore.id)
        # The next child has done the chore and had nothing to add. The
        # writer doing it again leaves their note for whoever is next.
        if current and current.get("from") != completion.child_id:
            self.storage.remove_handover_note(chore.id)

    async def async_clear_handover_note(self, chore_id: str) -> bool:
        """A parent removes the note on a chore. False when there was none."""
        if self.get_chore(chore_id) is None:
            raise TaskMateError("chore_not_found", chore_id=chore_id)
        removed = self.storage.remove_handover_note(chore_id)
        if removed:
            await self.storage.async_save()
            await self.async_refresh()
        return removed
