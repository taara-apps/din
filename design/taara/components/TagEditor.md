# TagEditor

Fixing a song's or album's details: title, artist, album, number and cover. An `AdwDialog` following the FormDialog pattern, opened from "Edit Details…" in the ContextMenu.

## Layout

- Header: Cancel, "Edit Details", and Save as the `suggested-action`. This is the one place Raag has a Save button, because it writes into the music files themselves.
- Cover at the top with a circular edit button: Choose Image… (`GtkFileDialog`), Paste, Remove.
- Fields as `AdwEntryRow`s: Title, Artist, Album, Album Artist; then Track Number, Disc Number and Year as `AdwSpinRow`s; Genre as an entry with suggestions.

## Rules

- With several songs selected, fields that differ show "Mixed" as placeholder text and are left alone unless typed in.
- Writing tags never changes the audio, and only touches the fields that changed. If a file is read-only, say so in a Banner and save nothing.
- After saving, a Toast confirms "Details saved for 12 songs" with Undo, which writes the old values back.

## The consumer provides

The selected songs and their current tags.

## Tokens

`dialog-bg` · `radius-cover` · `entry-bg` · `button-suggested-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
