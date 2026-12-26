# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""Saving changes to the calendars, with Undo and Redo, and what's deleted kept in Recently
Deleted. The window says what happened (see Window.toast)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Collection
from typing import TYPE_CHECKING

from .drops import Drop, Drops
from .i18n import _
from .model.eds import Backend, ChangedError, InBothError, LocalCalendar
from .model.history import History, name_of
from .model.trash import Deleted, Trash

if TYPE_CHECKING:
    from .window import Window


class Changes:
    def __init__(self, host: Window, backend: Backend, history: History, trash: Trash, drops: Drops):
        self.host, self.backend = host, backend
        self.history, self.trash, self.drops = history, trash, drops
        self.trash_changed: Callable[[], None] = lambda: None
        self._swapping = False  # an undo or redo is being written
        self._swaps: list[tuple[list, list]] = []  # those asked for meanwhile

    def write(
        self,
        ops: list,
        label: str,
        snapshots,
        on_success=None,
        failure: str | None = None,
        drops: list[Drop] = (),
        on_failure=None,
        calendars: list[str] = (),
        keeps: list[Callable[[], Deleted]] = (),
        toggles: Collection[str] = (),
        again: Callable[[], None] | None = None,
    ) -> None:
        """Run backend operations off the UI thread, in order; record undo on success.

        label: names the change in the history. snapshots: what to restore on
        undo, or a function of the ops' results. failure: the toast if it fails,
        and on_failure is called then. again: what its Try Again button does, so nothing
        that was typed is lost. drops: dragged events shown in place until
        this write is saved. calendars: the ones changed, when there are several ops,
        so each file is written once. keeps: one for each op, if they delete: what to
        keep in Recently Deleted (see Backend.plan_keep). toggles: the entries there that
        this change brings back.
        """
        batch = self.backend.batch(calendars)

        kept: list[Deleted] = []
        gone: list[Deleted] = []  # kept, and really deleted

        def run_all():
            if keeps:  # before anything is deleted
                kept.extend(keep() for keep in keeps)
                self.trash.add(kept)
                self.trash.save()
            results = []
            with batch:
                for i, op in enumerate(ops):
                    results.append(op())
                    gone.extend(kept[i : i + 1])
            snaps = snapshots(results) if callable(snapshots) else snapshots
            self.backend.note(snaps, self.history.left)
            return results, snaps

        def done(written, error):
            if error is not None:
                if kept:  # one of Din's own files changes as a whole, or not at all
                    left = [
                        e
                        for e in kept
                        if e not in gone or isinstance(self.backend.calendar(e.calendar), LocalCalendar)
                    ]
                    self.trash.drop({e.id for e in left})
                    self.save_trash()
                print(f"Din: {label} failed: {error.message}", file=sys.stderr)
                if isinstance(error, InBothError):  # undoing puts both calendars back as they were
                    snaps = snapshots([]) if callable(snapshots) else snapshots
                    for snap in snaps:
                        self.history.left.pop(name_of(*snap[:2]), None)  # not known
                    self.history.record(label, snaps)
                    self.host.toast(_("It may be in both calendars now: the server didn’t answer"), undo=True)
                    self.host.update_actions()
                else:
                    self.host.toast(failure or _("Couldn’t save the change"), again=again)
                if on_failure:
                    on_failure()
                self.drops.forget(drops)
                self.host.refresh()
                return
            self.drops.saved(drops)
            results, snaps = written
            if toggles:
                self.trash.toggle(toggles)
                self.save_trash()
            self.host.dismiss_undo()  # it was about the change before
            self.history.record(label, snaps, [*(e.id for e in kept), *toggles])
            if on_success:
                on_success(results)
            self.host.update_actions()

        self.backend.run(run_all, done)

    def unless_changed(
        self, now: Callable[[], list], write: Callable[[], None], possible: Callable[[], bool] = lambda: True
    ) -> Callable[[], None]:
        """What Try Again does: write again, but ask first if something was changed since
        it failed. now: the snapshots of what write changes. possible: does write still
        make sense then?"""
        before = now()

        def again() -> None:
            if now() == before:
                write()
                return
            anyway = {"again": write, "button": _("_Save Anyway")} if possible() else {}
            self.host.toast(_("Not saved: it has changed since then"), **anyway)

        return again

    def _swap(self, source: list, target: list, anyway: bool = False) -> None:
        """Restore the newest entry of source, saving the current state to target. One at a
        time: which one is next depends on whether this one can be restored. anyway: also
        if something else has changed it since."""
        if self._swapping:
            self._swaps.append((source, target))
            return
        entry = self.history.take(source)
        while entry is None and self._swaps:  # asked for more than there is
            source, target = self._swaps.pop(0)
            entry = self.history.take(source)
        if entry is None:
            return
        self.host.dismiss_undo()
        _label, snapshots, deleted = entry

        def restored(before, error) -> None:
            redo = source is self.history.redo
            try:
                if isinstance(error, ChangedError):
                    self.history.leave()
                    self._swaps.clear()  # those are older changes
                    self.host.toast(
                        _("Not redone: it has changed since then")
                        if redo
                        else _("Not undone: it has changed since then"),
                        undo=True,
                        again=lambda: source and source[-1] is entry and self._swap(source, target, True),
                        button=_("_Redo Anyway") if redo else _("_Undo Anyway"),
                    )
                elif error is not None:
                    print(f"Din: undo failed: {error.message}", file=sys.stderr)
                    self.host.toast(_("Couldn’t redo the change") if redo else _("Couldn’t undo the change"))
                    self.history.put_back()
                else:
                    if redo:  # it's the last change now, not the one a message may be about
                        self.host.dismiss_undo()
                    self.history.done(target, before)
                    self.drops.forget_saved()
                    if deleted:
                        self.trash.toggle(deleted)
                        self.save_trash()
                self.history.save()
                self.host.update_actions()
            finally:
                self._swapping = False
            if self._swaps:
                self._swap(*self._swaps.pop(0))

        operation = self.backend.plan_restore_all(snapshots, self.history.left, anyway)
        self._swapping = True
        self.backend.run(operation, restored)
        self.host.selection = []
        self.host.update_actions()

    def undo(self) -> None:
        self._swap(self.history.undo, self.history.redo)

    def redo(self) -> None:
        self._swap(self.history.redo, self.history.undo)

    def save_trash(self) -> None:
        """Written in the background."""

        def saved(_result, error) -> None:
            if error is not None:
                print(f"Din: couldn’t save Recently Deleted: {error.message}", file=sys.stderr)

        self.backend.run(self.trash.save, saved)
        self.trash_changed()
