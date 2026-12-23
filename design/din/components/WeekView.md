# WeekView

Din's week view: one column per day, events placed by time. A custom widget that lays out event widgets on a time grid, inside a `GtkScrolledWindow` that scrolls vertically.

## Layout

- Day headings across the top: short weekday in small muted bold, date number large. Today's number is in the accent text colour.
- An all-day strip under the headings for events without a time; multi-day events span their columns.
- Hours down the left in muted tabular figures, following the system's 12 or 24-hour setting, or the Time Format chosen in Preferences. One hour is 44px tall.
- Events are blocks with a 3px bar in their calendar's colour, the title and (when there is room) the time, in the `label` colour on the neutral fill. Overlapping events share the column side by side.
- A thin red line marks the current time, on today only.

## Behaviour

- Opens scrolled to the current hour (or 08:00 on other weeks).
- Click an event: EventPopover. Double-click empty time: a new event at that time (FormDialog). Drag an empty range: a new event with that range.
- Drag an event to move it, drag its top or bottom edge to change when it starts or ends; snaps to the minutes set in Preferences (15). Its place stays, faded, lines across the days show where it would begin and end (solid when another event does so too), and a label says when. A Toast offers Undo.
- Ctrl+drag selects events in a box; what's dragged brings the whole selection along. Alt copies instead of moving (at an edge, it moves both ends), Shift keeps the day or the time, Esc stops. The arrow keys move the selected events, and Ctrl+Up and Ctrl+Down change their end.
- While several events are selected, a floating bar has: Align Start Times, Make Same Length, Space Evenly, Duplicate, Copy, Cut, Delete, Clear Selection.
- Number of days follows the window: 7 when wide, 5 for a work week if chosen in Preferences, 3 below 550sp.

## Accessibility

Each event block has an accessible name ("Standup, Monday 9:00 to 9:30, Work"), and arrow keys move between events in time order.

## The consumer provides

The events for the week, each with start, end, title and calendar colour.

## Tokens

`chip-bg` · `calendar-now-line` · `week-hour-height` · `separator` · `link`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
