# FormDialog

Creating or editing one thing, like an event in Din or a playlist in Raag. Widget: `AdwDialog` with an `AdwToolbarView`, its content made of BoxedList groups.

## Layout

- Header bar: Cancel on the left, the dialog's title in the middle ("New Event", "Edit Event"), the commit button on the right as `.suggested-action` ("Add" when creating, "Done" when editing).
- Text fields are `AdwEntryRow`s, the first one focused when the dialog opens.
- Dates and times are rows that open a popover with a `GtkCalendar` or a time picker; the value shows on the row.
- Choices are `AdwComboRow`s; on/off is `AdwSwitchRow`.
- Group related fields; destructive actions on an existing item ("Delete Event") go in their own group at the bottom as an `AdwButtonRow` with `.destructive-action`.

## Rules

- The commit button is disabled until the form is valid (a title for an event). Explain why with the row's subtitle, not a pop-up.
- Escape or Cancel closes without saving; if something was typed, ask with an AlertDialog ("Discard Event?").
- Dates and times follow the system locale and 12/24-hour setting, or the format chosen in the app's Preferences. Never a fixed format.
- On narrow windows the dialog becomes a bottom sheet automatically; design for 360px wide.

## The consumer provides

The fields, the validation rule and what Add or Done does.

## Tokens

`dialog-bg` · `radius-dialog` · `dialog-width` · `padding-dialog` · `card-bg` · `row-min-height` · `button-suggested-bg` · `entry-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
