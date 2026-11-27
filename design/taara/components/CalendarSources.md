# CalendarSources

Where Din's calendars come from, set in Preferences. A page of the PreferencesDialog built from BoxedList groups.

## Groups

1. Calendars: every calendar with its colour, where it lives and how many events it holds; each row opens a subpage to rename, recolour, export or remove it. New Calendar… at the end.
2. Other Sources: Import From File… (an `.ics` through `GtkFileDialog`, choosing which calendar receives the events) and Subscribe to Calendar… (a web address, read-only, refreshed daily).
3. Online accounts (later version): a row that opens GNOME Settings' Online Accounts panel; Din never asks for passwords itself.

## Rules

- Local calendars are plain `.ics` files in Din's data folder, so they can be backed up, synced by other tools and opened by other apps.
- Importing never changes the source file. A Toast confirms "38 events imported" with Undo.
- Subscriptions are the only thing that uses the network, and only when the person adds one.
- Removing a calendar with events asks first (AlertDialog) because it can't be undone; exporting is offered in the same dialog.

## The consumer provides

The list of calendars and sources.

## Tokens

`dialog-bg` · `card-bg` · `link`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
