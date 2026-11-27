# NoteList

The list of notes in the selected folder, newest first. Widget: `GtkListView` with sections (a `GtkSectionModel`), rows built with `GtkSignalListItemFactory`.

## Row

- Title in bold (the note's first heading, else its file name), one line, ellipsized.
- Up to two lines of plain-text preview, muted, with Markdown symbols removed.
- Date in `.caption`, muted: a time for today, the weekday this week, the date after that. Follows the locale.
- A pin icon before the title for pinned notes.

## Sections

Pinned, then Today, Yesterday, This Week, and months ("October 2026"). Section titles are small, bold and muted.

## Rules

- Sort options (Modified, Created, Title) live in the list header's menu, not as visible buttons.
- New Note (Ctrl+N) creates a note in the current folder, selects it and puts the cursor in the editor. An untouched empty note is removed when you leave it.
- Selection mode (SelectionMode) for moving, tagging and trashing several notes; Delete moves to trash with an Undo toast.
- Empty folder: a compact StatusPage, "No Notes" / "Press Ctrl+N to write one."
- Must stay smooth with ten thousand notes: previews come from an index, never by reading every file while scrolling.

## The consumer provides

The notes model for the folder, with title, preview, date and pinned state.

## Tokens

`fill-neutral` · `label-secondary` · `bg-window`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
