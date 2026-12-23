# DateTimePicker

Choosing a date and time inside the event form. Widgets: an `AdwActionRow` (or a button) that opens a `GtkPopover`: a small month for the date (`widgets/minicalendar.py`), and a wheel each for the hour, the minute and AM or PM for the time (`widgets/pickers.py`, `widgets/wheel.py`).

## Rules

- The row shows the value in the locale's format ("Tue 10 Nov, 12:30" or "Tue, Nov 10, 12:30 PM"); the popover edits it.
- Hours follow the system's 12 or 24-hour setting, or the Time Format chosen in Preferences; with 12-hour time a round toggle group adds AM and PM.
- Minutes step by 5 with the arrows but accept any value typed.
- Changing Starts moves Ends by the same amount, keeping the duration. Ends can never be before Starts; the form shows why in the row's subtitle.
- All Day hides the time fields.
- Time zones: events use the system time zone unless another is chosen in the form's Time Zone row, which is hidden for all-day events.
- Keyboard: arrow keys move days in the calendar, Enter confirms, Escape cancels.

## The consumer provides

The value and the earliest allowed value.

## Tokens

`popover-bg` · `calendar-today-bg` · `entry-bg` · `radius-button`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
