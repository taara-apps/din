# LinksPanel

Linking notes with [[ ]], and seeing what links back. Widgets: `GtkSourceCompletion` for the suggestions, and an end sidebar (`AdwOverlaySplitView`, `sidebar-position: end`) for the info panel.

## Linking

- Typing `[[` opens suggestions of note titles, matching as you type, with each note's folder in muted text. Enter inserts `[[Note Title]]`.
- The last suggestion is always Create "…", which makes a new note with that title in the current folder.
- Links are styled in the accent text colour and underlined; Ctrl+click (or click when not editing) opens the linked note.
- Links to a missing note are shown muted with a dashed underline; clicking offers to create it.
- Renaming a note updates every `[[ ]]` that points to it, after asking once: "Update 3 Links?".

## Info panel

- Opened with the info button in the header bar or Alt+Enter; remembered between notes.
- Linked From: every note that links here, as BoxedList rows (title, folder). Click opens the note.
- Details: Created, Modified, Location, word count, tags.
- Below 860sp it slides over the editor instead of pushing it.

## The consumer provides

The index of note titles and links.

## Tokens

`link` · `popover-bg` · `card-bg` · `radius-card`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
