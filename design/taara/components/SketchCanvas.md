# SketchCanvas

Drawing and diagramming, for sketches inside Panna. A custom widget drawn with `GtkSnapshot`, using `GtkGestureStylus` for pens and `GtkGestureDrag`, zoom and pan gestures for mouse and touch.

## Layout

- Header bar: back to the note, the sketch's file name with "Saved", Undo, and the primary menu.
- The canvas fills the window: the view background with a faint dot grid on the 24px spacing step.
- Tools sit in a floating bar centred at the bottom: a round `AdwToggleGroup` with icon-only tools (Select, Pen, Shape, Text, Eraser), a separator, then colour swatches. Each tool has a tooltip and a single-key shortcut (V, P, R, T, E).
- Zoom sits bottom right: zoom out, the percentage (click to reset to 100%), zoom in.

## Colours

The swatches are ink, Blue 3, Orange 3, Green 4 and Red 3 from the GNOME palette, with More Colours… opening `GtkColorDialog`. In dark style the canvas background and ink swap, but the saved colours don't change.

## Rules

- Infinite canvas: drag with the middle button or two fingers to pan, Ctrl+scroll or pinch to zoom, Ctrl+0 to fit everything.
- Select tool: click or drag a box, move with the pointer or arrow keys, Delete removes, Ctrl+D duplicates.
- Shapes snap to the grid when Ctrl is held. Text uses the interface font.
- Saves automatically as an open JSON format. Export as PNG or SVG from the primary menu.
- Every action is undoable. Pressure from a stylus changes line width.

## The consumer provides

The `.sketch` file.

## Tokens

`bg-view` · `separator` · `popover-bg` · `shadow-popover` · `toggle-selected` · `focus-ring`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
