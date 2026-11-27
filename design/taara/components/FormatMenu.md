# FormatMenu

Formatting and inserting, from one header button, with a shortcut for everything. Widget: a `GtkMenuButton` in the editor's header bar opening a `GtkPopoverMenu`, with a round `AdwToggleGroup` at the top for the paragraph style.

## Why a menu and not a toolbar

GNOME apps keep the window calm and put commands in menus with shortcuts. A permanent formatting toolbar would crowd the header and duplicate what typing Markdown already does. People who know Markdown never need the menu; people who don't can find everything in it.

## Contents

1. Paragraph style: Text, H1, H2, H3 as a round toggle group (Ctrl+0 to Ctrl+3).
2. Bold (Ctrl+B), Italic (Ctrl+I), Code (Ctrl+E), Strikethrough.
3. Bulleted List, Numbered List, Checklist, Quote.
4. Insert: Link… (Ctrl+K), Image…, Table, Sketch.

## Rules

- Every item applies to the selection, or inserts at the cursor when nothing is selected.
- Items show their shortcut. The same shortcuts appear in the ShortcutsDialog under "Formatting".
- The button uses the `format-text-plain-symbolic` style icon with the tooltip "Format".
- Typing Markdown and using the menu produce exactly the same text in the file.

## The consumer provides

The editor whose selection the actions change.

## Tokens

`popover-bg` · `menu-item-hover` · `toggle-track` · `toggle-selected` · `radius-card` · `shadow-popover`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
