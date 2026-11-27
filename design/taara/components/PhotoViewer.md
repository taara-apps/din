# PhotoViewer

Viewing one photo in Yaad, with next and previous and an info panel. Built as a subpage in `AdwNavigationView`; the info panel is the end sidebar of an `AdwOverlaySplitView`.

## Layout

- Header bar: back on the left; the photo's title (or file name) with date and time as subtitle; then info, share and the primary menu on the right.
- The photo is scaled to fit and centred on the window background. Never cropped.
- Previous and next are circular `.osd` buttons on the left and right edges; they fade out after a moment without pointer movement and come back on movement.
- Info panel: details as label pairs (camera, size, folder, location). Toggled by the info button.

## Keys and gestures

Left and Right for previous and next, Ctrl+scroll or pinch to zoom, double-click to toggle fit and 100%, F11 for full screen, Delete to move to trash with an Undo toast, Escape to go back.

## Rules

- Open instantly from the grid using the thumbnail, then swap in the full image.
- Rotate lives in the menu. For anything more, "Open With…" hands the photo to another app.

## The consumer provides

The photo list and the current position in it.

## Tokens

`osd-bg` · `on-osd` · `bg-window` · `duration-normal`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
