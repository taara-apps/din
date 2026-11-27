# NoteBlocks

Images, tables and sketches inside a note. Each is a widget embedded in the editor at a `GtkTextChildAnchor`, while the file keeps plain Markdown.

## Image

- Stored in the file as `![caption](attachments/photo.jpg)`; inserting copies the picture into the vault's `attachments/` folder (picked with `GtkFileDialog`, or pasted, or dropped).
- Shown at up to the text column's width, rounded with `radius-cover`, caption underneath in muted text.
- Click opens it full size (PhotoViewer pattern); the menu offers Copy, Open With…, Remove.

## Table

- Stored as a Markdown table. Shown as a grid with a shaded header row and hairline borders; numbers right-aligned in tabular figures.
- Tab and Shift+Tab move between cells; Tab in the last cell adds a row. Row and column actions are in the block's right-click menu.
- Tables are for small lists of facts. No formulas and no sorting in version 1; if a cell needs a calculation, it belongs in a spreadsheet app.

## Sketch

- Stored as its own file next to the note (`flow.sketch`, an open JSON format), linked from the note as `![flow](flow.sketch)`.
- Shown as a read-only preview with its file name and an Open button; Open, or a double-click, opens it in the SketchCanvas.

## Rules

- A broken reference (missing image) shows a muted placeholder with "Image not found" and Choose File…, never a crash or empty space.
- Every block can be selected, cut, copied and undone like text.

## The consumer provides

The vault's attachments folder and the files each block points to.

## Tokens

`bg-window` · `card-border` · `radius-card` · `radius-cover` · `fill-neutral` · `focus-ring`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
