# FolderTree

Folders and tags in Panna's sidebar, mirroring the folders on disk. Widgets: `GtkListView` with a `GtkTreeListModel` and `GtkTreeExpander` rows, styled `.navigation-sidebar`.

## Contents, top to bottom

1. All Notes, with a count.
2. The vault's folders as a tree, exactly as they are on disk. Expanders open and close subfolders; Panna remembers which are open.
3. A Tags section, one row per tag with a small dot in the tag's colour.
4. Trash, at the bottom, only when it holds something.

## Rules

- Folders are real folders. Renaming or moving one here renames or moves it on disk, and changes made in Files appear here (watch with `GFileMonitor`).
- Rename with F2 or a double-click (inline editing); New Folder with Ctrl+Shift+N; drag notes onto a folder to move them.
- Folder right-click menu follows ContextMenu: New Note, New Folder, then Rename…, Open in Files, then Move to Trash last.
- Counts are muted and tabular. No other badges.
- Keyboard: arrow keys move, Right and Left expand and collapse, Enter opens.

## The consumer provides

The vault root, the tag list with colours, and the selected row.

## Tokens

`sidebar-bg` · `sidebar-row-selected-bg` · `label-secondary` · `icon-size`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
