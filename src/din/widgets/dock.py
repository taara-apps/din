# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

"""The bottom bar, like a dock: calendar buttons, the next event, tasks to do,
weather, world clocks and shortcut buttons. Which of them and in what order is
up to the user (Preferences → Bottom Bar)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from gi.repository import Adw, Gdk, GObject, Graphene, Gtk, Pango

from .. import worldclock
from ..i18n import N_, _, ngettext
from .draw import fmt_time
from .style import color_css_class, set_color_class

if TYPE_CHECKING:
    from ..window import Window

# id, name, description (in Preferences)
ITEMS = [
    ("calendars", N_("Calendars"), N_("A button for each calendar, to show or hide it")),
    ("next-event", N_("Next event"), N_("What’s coming up, and when")),
    ("tasks-due", N_("Tasks for today"), N_("How many tasks are due today or overdue")),
    ("weather", N_("Weather"), N_("The weather now, for the place set under Online Extras")),
    ("world-clocks", N_("World clocks"), N_("The time in the cities under World Clocks")),
    ("new-event", N_("New event button"), None),
    ("today", N_("Today button"), None),
    ("search", N_("Search button"), None),
    ("jump", N_("Go to date button"), None),
    ("print", N_("Print button"), None),
]
BUTTONS = {  # icon, tooltip, action
    "new-event": ("list-add-symbolic", N_("New Event"), "win.new-event"),
    "today": ("din-today-symbolic", N_("Go to Today"), "win.today"),
    "search": ("system-search-symbolic", N_("Search"), "win.search"),
    "jump": ("x-office-calendar-symbolic", N_("Go to Date"), "win.jump"),
    "print": ("document-print-symbolic", N_("Print"), "win.print"),
}
NEXT_EVENT_DAYS = 7  # how far ahead "Next event" looks
DRAG_ICON_MARGIN = 16  # around a dragged row, for its tilt and shadow (style.css)


def shown_items(config) -> list[str]:
    known = {item for item, _name, _description in ITEMS}
    return [item for item in (config["dock"] or []) if item in known]


class Dock:
    """Builds the bar's items and keeps them up to date."""

    def __init__(self, window: Window, box: Gtk.Box):
        self.window, self.box = window, box
        self._items: list[tuple[str, Gtk.Widget]] = []
        self._chips_state = None
        self.rebuild()

    def rebuild(self) -> None:
        """The chosen items changed."""
        while child := self.box.get_first_child():
            self.box.remove(child)
        self._items, self._chips_state = [], None
        for item in shown_items(self.window.config):
            widget = self._make(item)
            self.box.append(widget)
            self._items.append((item, widget))
        # Nothing to show: no empty strip with only its ⋮ (adding an item in
        # Preferences → Bottom Bar brings it back).
        self.box.get_parent().set_visible(bool(self._items))
        self.update()

    def update(self) -> None:
        """Events, tasks, calendars or the time changed."""
        for item, widget in self._items:
            update = getattr(self, "_update_" + item.replace("-", "_"), None)
            if update:
                update(widget)

    def _make(self, item: str) -> Gtk.Widget:
        if item in BUTTONS:
            icon, tooltip, action = BUTTONS[item]
            return Gtk.Button(
                icon_name=icon,
                tooltip_text=_(tooltip),
                action_name=action,
                valign=Gtk.Align.CENTER,
                css_classes=["flat"],
            )
        if item == "calendars":
            # Takes the room there is, so what comes after it is at the end of the bar.
            box = Gtk.Box(spacing=8, hexpand=True)
            box.update_property([Gtk.AccessibleProperty.LABEL], [_("Calendars")])
            return box
        if item == "weather":
            box = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER, margin_start=8, margin_end=8)
            box.append(Gtk.Image())
            box.append(Gtk.Label(css_classes=["numeric"]))
            return box
        # Next event, tasks and clocks: a flat button with a label, opening what it's about.
        # Never squeezed to nothing: on a narrow window the bar scrolls instead.
        label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, max_width_chars=36, width_chars=12)
        content = Gtk.Box(spacing=8)
        if item == "next-event":
            content.append(Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["event-dot"]))
        else:
            icon = "task-due-symbolic" if item == "tasks-due" else "din-clock-symbolic"
            content.append(Gtk.Image(icon_name=icon))
        content.append(label)
        button = Gtk.Button(child=content, valign=Gtk.Align.CENTER, css_classes=["flat"])
        button.label = label
        button.connect("clicked", lambda b, item=item: self._activate(item, b))
        return button

    def _activate(self, item: str, button: Gtk.Button) -> None:
        w = self.window
        if item == "next-event" and getattr(button, "occurrence", None):
            w._show_occurrence(button.occurrence)
        elif item in ("tasks-due", "world-clocks"):
            w.show_sidebar_section("tasks" if item == "tasks-due" else "clocks")

    # -- items --------------------------------------------------------------------

    def _update_calendars(self, box: Gtk.Box) -> None:
        cals = self.window.backend.sorted_calendars()
        state = [(c.uid, c.name, c.color, c.visible) for c in cals]
        if state == self._chips_state:
            return
        self._chips_state = state
        while child := box.get_first_child():
            box.remove(child)
        for cal in cals:
            # A small check in the calendar's color; hidden, it's an empty box and the
            # name dims, so it's not only the color that tells.
            check = Gtk.Image(
                icon_name="object-select-symbolic",
                valign=Gtk.Align.CENTER,
                css_classes=["chip-check", color_css_class(cal.color) if cal.visible else "off"],
            )
            label = Gtk.Label(label=cal.name, max_width_chars=26)
            if len(cal.name) > 10:  # short names are never cut; long ones keep a few letters
                label.set_ellipsize(Pango.EllipsizeMode.END)
                label.set_width_chars(8)
            if not cal.visible:
                label.add_css_class("dimmed")
            content = Gtk.Box(spacing=8)
            content.append(check)
            content.append(label)
            chip = Gtk.ToggleButton(
                child=content,
                active=cal.visible,
                tooltip_text=_("Show or Hide This Calendar"),
                valign=Gtk.Align.CENTER,
                css_classes=["calendar-chip"],
            )
            chip.update_property([Gtk.AccessibleProperty.LABEL], [cal.name])
            chip.connect("toggled", lambda b, c=cal: self.window.backend.set_visible(c, b.get_active()))
            box.append(chip)

    def _update_next_event(self, button: Gtk.Button) -> None:
        now = datetime.now()
        occs = self.window.backend.occurrences(now, now + timedelta(days=NEXT_EVENT_DAYS))
        upcoming = [o for o in occs if not o.is_banner and o.start > now]
        occ = min(upcoming, key=lambda o: o.start) if upcoming else None
        button.occurrence = occ
        dot = button.get_child().get_first_child()
        dot.set_visible(occ is not None)
        if occ is None:
            button.label.set_label(_("Nothing coming up"))
            button.set_tooltip_text(None)
            return
        set_color_class(dot, occ.color)
        title, minutes = occ.event.title, int((occ.start - now).total_seconds() // 60) + 1
        if minutes <= 60:
            text = ngettext("{title} in {n} minute", "{title} in {n} minutes", minutes).format(
                title=title, n=minutes
            )
        elif occ.start.date() == now.date():
            text = _("{title} at {time}").format(title=title, time=fmt_time(occ.start))
        elif occ.start.date() == now.date() + timedelta(days=1):
            text = _("{title} tomorrow at {time}").format(title=title, time=fmt_time(occ.start))
        else:
            text = _("{title} on {day} at {time}").format(
                title=title, day=occ.start.strftime("%A"), time=fmt_time(occ.start)
            )
        button.label.set_label(text)
        button.set_tooltip_text(_("Show Next Event"))

    def _update_tasks_due(self, button: Gtk.Button) -> None:
        today = date.today()
        due = [t for t in self.window.backend.tasks() if not t.done and t.due_date and t.due_date <= today]
        button.label.set_label(
            ngettext("{n} task for today", "{n} tasks for today", len(due)).format(n=len(due))
            if due
            else _("No tasks for today")
        )
        # The "due" icon only when something is due; a plain check box otherwise.
        button.get_child().get_first_child().set_from_icon_name(
            "task-due-symbolic" if due else "checkbox-checked-symbolic"
        )
        button.set_tooltip_text(_("Show Tasks"))

    def _update_world_clocks(self, button: Gtk.Button) -> None:
        zones = self.window.config["world-clocks"]
        if not zones:
            button.label.set_label(_("No world clocks"))
        else:
            button.label.set_label(
                " · ".join(
                    _("{city} {time}").format(city=worldclock.city_name(z), time=worldclock.describe(z)[0])
                    for z in zones
                )
            )
        button.set_tooltip_text(_("Show World Clocks"))

    def _update_weather(self, box: Gtk.Box) -> None:
        weather = getattr(self.window, "weather", None)
        now = weather.now() if weather else None
        box.set_visible(now is not None)
        if now:
            image, label = box.get_first_child(), box.get_last_child()
            image.set_from_icon_name(now.icon)
            label.set_label(now.temperature_text)
            box.set_tooltip_text(now.summary)


class DockPage(Adw.PreferencesPage):
    """Preferences → Bottom Bar: show the bar, and pick and order its items."""

    def __init__(self, window: Window):
        super().__init__(title=_("Bottom Bar"), icon_name="din-bottom-bar-symbolic", name="dock")
        self.window, self.config = window, window.config
        top = Adw.PreferencesGroup()
        show = Adw.SwitchRow(
            title=_("Show the _Bottom Bar"), use_underline=True, active=self.config["footbar"]
        )
        show.connect("notify::active", self._on_show)
        top.add(show)
        self.add(top)
        self._group = Adw.PreferencesGroup(
            title=_("Items"),
            description=_("What the bar shows, from left to right. Drag the handles to change the order."),
        )
        show.bind_property("active", self._group, "sensitive", GObject.BindingFlags.SYNC_CREATE)
        self.add(self._group)
        self._rows: list[Adw.ActionRow] = []
        self._fill()

    def _on_show(self, row, _pspec) -> None:
        self.config["footbar"] = row.get_active()
        self.window.apply_settings()

    def _fill(self, focus: str | None = None) -> None:
        """Rows for the shown items in their order, then the others. The shown ones
        are reordered by dragging their handle, or with Alt+↑ and Alt+↓."""
        for row in self._rows:
            self._group.remove(row)
        self._rows = []
        shown = shown_items(self.config)
        names = {item: (name, description) for item, name, description in ITEMS}
        order = shown + [item for item, _n, _d in ITEMS if item not in shown]
        for item in order:
            name, description = names[item]
            row = Adw.ActionRow(title=_(name), subtitle=_(description) if description else "")
            row.item = item
            movable = item in shown
            handle = Gtk.Image(
                icon_name="list-drag-handle-symbolic",
                valign=Gtk.Align.CENTER,
                css_classes=["drag-handle"],
                sensitive=movable,
            )
            row.add_prefix(handle)
            switch = Gtk.Switch(active=movable, valign=Gtk.Align.CENTER)
            switch.connect("notify::active", lambda s, _p, it=item: self._toggle(it, s.get_active()))
            row.add_suffix(switch)
            row.set_activatable_widget(switch)
            if movable:
                handle.set_tooltip_text(_("Drag to Reorder (Alt+↑ or Alt+↓)"))
                handle.set_cursor_from_name("grab")
                self._make_draggable(row, handle)
                keys = Gtk.ShortcutController()
                for accel, step in (("<Alt>Up", -1), ("<Alt>Down", 1)):
                    keys.add_shortcut(
                        Gtk.Shortcut.new(
                            Gtk.ShortcutTrigger.parse_string(accel),
                            Gtk.CallbackAction.new(lambda *_a, it=item, st=step: self._move(it, st) or True),
                        )
                    )
                row.add_controller(keys)
            self._group.add(row)
            self._rows.append(row)
            if focus == item:  # keep the keyboard where it was
                switch.grab_focus()

    # -- dragging ---------------------------------------------------------------------

    def _make_draggable(self, row: Adw.ActionRow, handle: Gtk.Widget) -> None:
        source = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        source.connect("prepare", lambda _s, x, y: self._prepare(row, handle, x, y))
        source.connect("drag-begin", lambda _s, drag: self._drag_begin(row, drag))
        source.connect("drag-end", lambda *_args: self._drag_end(row))
        handle.add_controller(source)
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        target.connect("motion", lambda _t, _x, y: self._drop_motion(row, y))
        target.connect("leave", lambda _t: self._drop_mark(row, None))
        target.connect("drop", lambda _t, value, _x, y: self._drop(row, value, y))
        row.add_controller(target)

    def _prepare(self, row, handle, x, y) -> Gdk.ContentProvider:
        ok, point = handle.compute_point(row, Graphene.Point().init(x, y))
        self._grab = (point.x, point.y) if ok else (x, y)  # where the row was picked up
        return Gdk.ContentProvider.new_for_value(row.item)

    def _drag_begin(self, row, drag) -> None:
        """The row floats under the pointer, a little tilted; its place stays dimmed."""
        copy = Adw.ActionRow(title=row.get_title(), subtitle=row.get_subtitle())
        copy.add_prefix(Gtk.Image(icon_name="list-drag-handle-symbolic", css_classes=["drag-handle"]))
        copy.add_suffix(Gtk.Switch(active=True, valign=Gtk.Align.CENTER))
        frame = Gtk.ListBox(css_classes=["boxed-list", "dragged-row"], selection_mode=Gtk.SelectionMode.NONE)
        frame.append(copy)
        frame.set_size_request(row.get_width(), row.get_height())
        Gtk.DragIcon.get_for_drag(drag).set_child(frame)
        margin = DRAG_ICON_MARGIN  # room for the tilt and the shadow
        drag.set_hotspot(int(self._grab[0]) + margin, int(self._grab[1]) + margin)
        row.add_css_class("dragged-away")

    def _drag_end(self, row) -> None:
        row.remove_css_class("dragged-away")
        for other in self._rows:
            self._drop_mark(other, None)

    def _drop_side(self, row, y) -> str:
        return "above" if y < row.get_height() / 2 else "below"

    def _drop_mark(self, row, side: str | None) -> None:
        """A line in the accent color where the dragged row will land."""
        for name in ("above", "below"):
            (row.add_css_class if side == name else row.remove_css_class)(f"drop-{name}")

    def _drop_motion(self, row, y) -> Gdk.DragAction:
        if row.item not in shown_items(self.config):
            self._drop_mark(row, None)
            return 0
        for other in self._rows:
            if other is not row:
                self._drop_mark(other, None)
        self._drop_mark(row, self._drop_side(row, y))
        return Gdk.DragAction.MOVE

    def _drop(self, row, item: str, y) -> bool:
        """item was dropped on row: it goes just above or below it."""
        shown = shown_items(self.config)
        if item not in shown or row.item not in shown or row.item == item:
            return False
        shown.remove(item)
        index = shown.index(row.item) + (1 if self._drop_side(row, y) == "below" else 0)
        shown.insert(index, item)
        self._save(shown, item)
        return True

    # -- the keyboard, and saving ------------------------------------------------------

    def _save(self, shown: list[str], focus: str) -> None:
        self.config["dock"] = shown
        self.window.dock.rebuild()
        self._fill(focus)

    def _move(self, item: str, step: int) -> None:
        shown = shown_items(self.config)
        i = shown.index(item)
        j = max(0, min(len(shown) - 1, i + step))
        shown.insert(j, shown.pop(i))
        self._save(shown, item)

    def _toggle(self, item: str, on: bool) -> None:
        shown = shown_items(self.config)
        if on and item not in shown:
            shown.append(item)
        elif not on and item in shown:
            shown.remove(item)
        else:
            return
        self._save(shown, item)
