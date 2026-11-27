# SelectionMode

Choosing several items to act on them together. Built from the grid or list's own selection (`GtkMultiSelection`), a changed header bar, and a `GtkActionBar` at the bottom.

## Getting in and out

- In: a "Select" button in the header bar, Ctrl+click or Shift+click on an item, a long press on touch, or Ctrl+A.
- Out: Cancel in the header bar, Escape, or finishing an action.

## Layout

- Header bar: Cancel on the left, "N Selected" as the title, Select All on the right.
- Each item shows a round check in its top-left corner; selected items get the accent outline and a filled check.
- Action bar at the bottom: actions that add or share on the left; the destructive action alone on the right.

## Rules

- Single click toggles an item while in selection mode; it never opens it.
- Actions act on every selected item and say how many in their result ("3 photos moved to trash" with Undo).
- Disable actions that don't apply to the whole selection instead of hiding them.

## The consumer provides

The actions and what they do with the selected items.

## Tokens

`accent-bg` · `on-accent` · `button-destructive-bg` · `gap-photo`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
