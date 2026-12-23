# EventPopover

What appears when you click an event: the details at a glance, with Edit. Widget: a `GtkPopover` pointing at the event.

## Contents

1. The calendar's colour dot, the title (`.title-4`), and the date and time on one line in muted text. Repeating events add "Repeats every Tuesday".
2. Only the details that exist, one per line with a symbolic icon: location, reminder, calendar, notes (first three lines).
3. A footer: a flat trash button on the left, Edit… on the right.

## Rules

- Read-only. Changes happen in the event FormDialog opened by Edit… or Enter.
- Delete moves the event to trash with an Undo toast. For a repeating event, a small AlertDialog asks "Delete Only This Event?" with this event, this and the following events, or all events (see AlertDialog).
- Escape or clicking elsewhere closes it. It never covers the event it points at.
- Links and addresses in the location and notes can be clicked.

## The consumer provides

The event.

## Tokens

`popover-bg` · `radius-card` · `shadow-popover` · `label-secondary` · `popover-width`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
