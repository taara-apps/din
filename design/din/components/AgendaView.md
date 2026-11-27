# AgendaView

Din's list view: upcoming events grouped by day. Widget: a `GtkListView` with sections, one section per day.

## Layout

- Day label on the left: "Today", "Tomorrow", the weekday for this week, then the date; the date in muted text underneath.
- Each event: a calendar-colour bar, the time range (or "All day") in muted tabular figures, the title, and the location in muted text if there is one.
- Days with no events are left out. The list starts today and loads further ahead as you scroll.

## Rules

- The default view on narrow windows and the best view for keyboard and screen-reader users: every event is a focusable row with its full description as the accessible name.
- Click or Enter opens the EventPopover; Delete moves the event to trash with Undo.
- Past events of today stay, dimmed, until the day ends.
- Nothing coming up: a compact StatusPage, "No Upcoming Events".

## The consumer provides

Events from today onward, sorted by start time.

## Tokens

`separator` · `label-secondary` · `row-min-height`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
