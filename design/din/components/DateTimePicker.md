# DateTimePicker

Choosing a date and time inside the event form. Widgets: an `AdwActionRow` (or a button) that opens a `GtkPopover` holding a `GtkCalendar` and two `GtkSpinButton`s for hours and minutes.

## Rules

- The row shows the value in the locale's format ("Tue 10 Nov, 12:30" or "Tue, Nov 10, 12:30 PM"); the popover edits it.
- Hours follow the system's 12 or 24-hour setting, or the Time Format chosen in Preferences; with 12-hour time a round toggle group adds AM and PM.
- Minutes step by 5 with the arrows but accept any value typed.
- Changing Starts moves Ends by the same amount, keeping the duration. Ends can never be before Starts; the form shows why in the row's subtitle.
- All Day hides the time fields.
- Time zones: events use the system time zone. A Time Zone row appears in the form only when the event's zone differs from the system's.
- Keyboard: arrow keys move days in the calendar, Enter confirms, Escape cancels.

## The consumer provides

The value and the earliest allowed value.

## Tokens

`popover-bg` · `calendar-today-bg` · `entry-bg` · `radius-button`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
