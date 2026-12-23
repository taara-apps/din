# CalendarView

Din's month and week views, the one big custom widget in Taara. libadwaita has no calendar grid, so Din draws it, but it must look and behave like the rest of GNOME.

## Header

Sidebar toggle and a Today button on the left; a round `AdwToggleGroup` (see ToggleGroup) with Month, Week and Agenda in the middle; New Event (`list-add-symbolic`) and the primary menu on the right. Under it, the month and year as `.title-4` with previous and next buttons.

## Month view

- Seven columns starting on the locale's first day of the week. Weekday names abbreviated, small, bold and muted.
- Days outside the month are muted. Today's number sits in an accent-coloured circle; this is the only use of the accent in the grid.
- Events are chips: a 3px bar in the calendar's colour, the title (and start time for timed events) in the `label` colour on the neutral fill (`chip-bg`). Never coloured text.
- When a day overflows, the last line becomes "+N more", which opens a popover with that day's events.
- Click a day to select it; double-click or Enter creates an event on it (FormDialog).

## Week view

Hours down the left in muted tabular figures, one column per day, events as blocks with the same 3px colour bar, and a thin red line for the current time. All-day events sit in a strip above the hours.

## Rules

- Draw it with GTK widgets and the theme's named colours (`var(--accent-bg-color)`, `var(--border-color)`, the window and view backgrounds), so it follows light, dark and the app's accent (the user's, or the Taara UI kit's).
- Calendar colours come from the person's calendars, never from Taara.
- Keyboard: arrow keys move the selected day, Page Up and Page Down change month, T jumps to today.
- Below 550sp, the month view shows dots instead of chips and lists the selected day's events underneath.

## The consumer provides

The events, their calendars' colours and the selected date.

## Tokens

`calendar-today-bg` · `calendar-today-fg` · `chip-bg` · `radius-chip` · `separator` · `month-cell-min-height` · `label-secondary`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
