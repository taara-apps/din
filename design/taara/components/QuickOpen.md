# QuickOpen

Jumping to any note by typing part of its name. Widget: an `AdwDialog` holding a `GtkSearchEntry` and a `GtkListView` of matches, opened with Ctrl+O ("Go to Note…" in the primary menu).

## Rules

- Opens with the entry focused and recent notes listed before anything is typed.
- Matches titles by fuzzy search; the matched letters are highlighted. Each result shows its folder in muted text.
- Up and Down move, Enter opens, Escape closes. Ctrl+Enter creates a new note with the typed title.
- Results appear as you type, with no Search button and no delay you can feel.
- This finds notes by name. Searching inside notes is Search (Ctrl+Shift+F), which shows matching lines.

## The consumer provides

The note titles and the recent-notes list.

## Tokens

`dialog-bg` · `scrim` · `entry-bg` · `focus-ring` · `link` · `radius-dialog`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
