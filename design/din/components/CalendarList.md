# CalendarList

The list of calendars in Din's sidebar, with their colours and visibility. Widgets: a `GtkCalendar` for the small month and a `GtkListBox` with `.navigation-sidebar` for the calendars.

## Small month

- A `GtkCalendar` at the top of the sidebar. Today is marked by the accent; the selected day has an outline; days with events have a dot (`mark_day`).
- Clicking a day moves the main view to it. It follows the locale's first day of the week.

## Calendars

- Grouped by where they live: "On This Computer", then one group per connected account, then "Other Calendars" (subscriptions and holidays).
- Each row: a rounded checkbox filled with the calendar's colour (checked means shown), then the name. The checkbox is the only place the calendar colour appears in the sidebar.
- Clicking the checkbox shows or hides the calendar's events at once; it never deletes anything.
- Right-click (ContextMenu): Edit Calendar… (name and colour), Export…, then Remove last. Removing a local calendar with events asks first (AlertDialog), since it can't be undone.
- New Calendar… sits at the bottom of the list as a flat button row.

## Rules

- Calendar colours come from the GNOME palette by default (Blue 3, Green 4, Orange 3, Purple 3, Red 3, Yellow 4, Brown 3) and can be changed with `GtkColorDialog`. Never two calendars with the same default colour.
- A checkbox's colour is never the only signal: hidden calendars also show an empty box.

## The consumer provides

The calendar list with names, colours, sources and visibility.

## Tokens

`sidebar-bg` · `calendar-today-bg` · `label-secondary`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
