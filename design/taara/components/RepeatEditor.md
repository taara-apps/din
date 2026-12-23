# RepeatEditor

Setting how an event repeats, in plain words. A subpage of the event FormDialog (an `AdwNavigationView` page), built from BoxedList rows.

## Rows

1. Repeats: Never, Daily, Weekly, Monthly, Yearly (`AdwComboRow`).
2. Every: a number and the unit ("2 weeks") (`AdwSpinRow`).
3. On: for weekly, seven round day toggles in the locale's week order; for monthly, "On day 10" or "On the second Tuesday".
4. Ends: Never, On a date (DateTimePicker), or After a number of times.

## Rules

- A plain sentence under the rows says what will happen: "Every Tuesday and Thursday", "Every 2 months on the second Tuesday, 6 times".
- The FormDialog's Repeat row shows the same sentence.
- Stored as a standard iCalendar RRULE, so it works with every other calendar app.
- Editing a repeating event asks once whether the change is for this event, this and the following events, or all events (see AlertDialog).
- No custom rules beyond what these rows can express. Anything else imported from another app is kept and shown read-only as its sentence.

## The consumer provides

The rule being edited and the event's start date.

## Tokens

`card-bg` · `fill-neutral` · `fill-raised` · `accent-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
