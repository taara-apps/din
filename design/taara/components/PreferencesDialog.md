# PreferencesDialog

The app's settings window, opened from the primary menu. Widget: `AdwPreferencesDialog` with `AdwPreferencesPage` and `AdwPreferencesGroup`.

## Rules

- Open it from "Preferences" in the primary menu and with Ctrl+,.
- One page when there are fewer than about 15 settings. More: split into pages with icons (General, Library, Playback), which become a view switcher automatically. A view switcher has no room for more than about five pages: use a sidebar of pages with search, as Din does.
- Every setting takes effect immediately. No Apply or Save buttons.
- Groups are titled in header capitalisation. Rows follow BoxedList.
- Store settings in GSettings, so `gsettings` and backups work.
- Fewer settings is better. Before adding one, ask whether a good default would do.

## Raag example

Library: Music Folder, Watch for New Files. Playback: Gapless Playback, Volume Levelling.

## The consumer provides

The pages, groups and rows, bound to GSettings keys.

## Tokens

`dialog-bg` · `scrim` · `radius-dialog` · `dialog-width` · `padding-dialog` · `gap-group` · `card-bg` · `card-border` · `row-min-height`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
