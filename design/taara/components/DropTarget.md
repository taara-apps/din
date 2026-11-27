# DropTarget

What the window shows while someone drags files onto it. Widget: `GtkDropTarget` on the window content, with an overlay that appears during the drag.

## Rules

- While files are dragged over the window, the content shows a dashed accent outline with a large icon and one line saying what will happen ("Drop to Add Music", "Drop to Import Photos", "Drop to Add Events" for .ics files).
- Accept only what the app can use; if nothing in the drag is usable, don't show the overlay.
- After the drop, add the items and confirm with a Toast that has Undo ("12 songs added").
- Dropping files never moves or deletes the originals.
- Dragging out works too: songs and photos can be dragged into Files or other apps.

## The consumer provides

The accepted types, the overlay text and what happens on drop.

## Tokens

`accent-bg` · `accent-text` · `radius-card` · `bg-window`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
