# CalendarSources

Where Din's calendars come from, set in Preferences. A page of the PreferencesDialog built from BoxedList groups.

## Groups

1. Calendars: every calendar with its colour, where it lives and how many events it holds; each row opens a subpage to rename, recolour, export or remove it. New Calendar… at the end.
2. Other Sources: Import From File… (an `.ics` through `GtkFileDialog`, choosing which calendar receives the events) and Subscribe to Calendar… (a web address, read-only, refreshed daily).
3. Online accounts (later version): Din's own sign-in, which also works on desktops without GNOME Online Accounts. Passwords and tokens are kept in the system keyring.

## Rules

- Local calendars are plain `.ics` files in Din's data folder, so they can be backed up, synced by other tools and opened by other apps.
- Importing never changes the source file. A Toast confirms "38 events imported" with Undo.
- Only subscriptions and accounts the person adds use the network.
- Removing a calendar with events asks first (AlertDialog) because it can't be undone; exporting is offered in the same dialog.

## The consumer provides

The list of calendars and sources.

## Tokens

`dialog-bg` · `card-bg` · `link`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
