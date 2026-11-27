# QueuePanel

What plays next, reorderable by drag or keyboard. An end sidebar of an `AdwOverlaySplitView`, holding a `GtkListView` with drag-and-drop reordering.

## Layout

- Header: "Queue", a flat Clear button, and close.
- Now Playing (one row, bold, on the neutral fill), then Next.
- Rows: a drag handle, small cover, title and artist, and a remove button that appears on hover.

## Rules

- Drag a row to reorder; while dragging it lifts slightly and the list makes room with a short animation. Alt+Up and Alt+Down move the focused row, for keyboard users.
- Play Next puts songs at the top of Next; Add to Queue puts them at the end (see ContextMenu).
- Removing a row or clearing the queue shows a Toast with Undo.
- Double-click a row to play it now. The queue is saved and restored on next launch.
- Opened from the FullPlayer's Queue button or with Ctrl+L.

## The consumer provides

The queue and the current position in it.

## Tokens

`fill-neutral` · `shadow-dialog` · `radius-cover-small` · `duration-normal`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
