# ContextMenu

The menu that opens on right-click or long press, in the same order in every app. Widget: `GtkPopoverMenu` built from a `GMenuModel`, also used by the row and card menu buttons.

## Section order

1. Do it now: Play, Play Next, Add to Queue (Raag); Open, Slideshow (Yaad); Edit (Din).
2. Put it somewhere: Add to Playlist, Add to Album, Move to Calendar (submenus).
3. Go somewhere: Go to Album, Go to Artist, Show on Map.
4. Change or inspect: Edit Details…, Properties, Open Containing Folder.
5. Remove, always last and on its own: Move to Trash, Remove from Playlist, Delete Event.

## Rules

- Items in header capitalisation. "…" only when the item opens a dialog.
- Show the keyboard shortcut when there is one.
- The same item has the same name everywhere it appears (menu, button, shortcut list).
- With several items selected, the menu acts on all of them and says so where it matters ("Move 3 Photos to Trash").
- The row's hover menu button and right-click show exactly the same menu.

## The consumer provides

The menu model and the actions it calls.

## Tokens

`popover-bg` · `menu-item-hover` · `radius-card` · `popover-width` · `shadow-popover` · `error` · `separator`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
