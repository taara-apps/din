# Panna

Panna (पन्ना, said "PUN-naa") means page in Hindi and Urdu. It is Taara's notes app: Markdown notes kept as plain files in a folder you choose, with images, tables, links between notes and sketches.

## Name and words

| Field | Text |
| --- | --- |
| Name | Panna |
| Summary (AppStream, 35 characters max) | Write, sketch and plan in one place |
| Developer | Taara |
| App ID | `io.github.taara_apps.Panna` |
| Keywords | notes, markdown, notebook, sketch, whiteboard, table, journal, wiki |
| Desktop categories | `Office;Utility;TextEditor;` |

Description for AppStream and Flathub. List only what the current release does:

> Panna keeps your notes as plain Markdown files in a folder on your computer, so they are always yours and open in any editor. Organise notes in folders and tags, link them together, add images and tables, and sketch ideas right next to your writing.

## Brand kit

| File | Use |
| --- | --- |
| `io.github.taara_apps.Panna.svg` (App icons group) | The app icon; also exported as PNG at 16, 24, 32, 48, 64, 128, 256 and 512px |
| `io.github.taara_apps.Panna-symbolic.svg` | Monochrome 16px icon for GNOME's symbolic contexts (search results, notifications) |
| `panna-wordmark.svg`, `panna-wordmark-on-dark.svg` | The name, drawn in the same stroke-and-circle letters as the Taara wordmark |
| `panna-lockup.svg`, `panna-lockup-on-dark.svg` | Icon and wordmark together: README headers, the website |
| `panna-banner.png`, `panna-banner-dark.png` | 1280 × 640: GitHub social preview, website and announcement posts |

Panna's colours are the icon's: Green 5 `#26a269` and its deeper base `#1b6e47`, with the paper whites and an Orange 4 `#e66100` pen stroke. These are for the icon, banners and website. Inside the app, Panna uses the user's accent colour like every Taara app.

Flathub and GNOME Software banner colours (in the metainfo file):

```xml
<branding>
  <color type="primary" scheme_preference="light">#d7f5e1</color>
  <color type="primary" scheme_preference="dark">#183d2b</color>
</branding>
```

Don't recolour the icon, set "Panna" in a font in place of the wordmark, or use the Taara mark as Panna's icon. "A Taara app" is the only way the family name appears next to Panna's.

## Which component goes where

Panna uses the shared components plus nine of its own (the Panna group).

| Part of the app | Component |
| --- | --- |
| Window and panes | AppWindow, NotesLayout |
| Folders and tags | FolderTree |
| List of notes | NoteList, with SelectionMode for bulk moves |
| Writing | NoteEditor, FormatMenu |
| Images, tables, sketches in a note | NoteBlocks |
| Links and backlinks | LinksPanel |
| Drawing | SketchCanvas |
| Jump to a note | QuickOpen |
| Search inside notes | Search |
| Right-click on notes and folders | ContextMenu |
| Moving to trash, undo | Toast |
| Deleting from trash for good | AlertDialog |
| First run (no folder chosen yet) | StatusPage: "Choose Where to Keep Your Notes" with Choose Folder… |
| Empty folder | StatusPage (compact): "No Notes" |
| Note changed on disk, folder missing | Banner |
| Indexing a large folder | Progress |
| Dropping files on the window | DropTarget: "Drop to Add to Notes" |
| Settings | PreferencesDialog: Notes Folder, Editor (font, spell checking, word count), Attachments |
| Shortcuts list | ShortcutsDialog |
| About | AboutDialog, developer "Taara" |

## Keyboard shortcuts

The shared shortcuts in Layout and Components apply. Panna adds:

| Shortcut | Action |
| --- | --- |
| Ctrl+N | New Note |
| Ctrl+Shift+N | New Folder |
| Ctrl+O | Go to Note… (QuickOpen) |
| Ctrl+F | Find in this note |
| Ctrl+Shift+F | Search all notes |
| Ctrl+K | Insert Link |
| Ctrl+B, Ctrl+I, Ctrl+E | Bold, Italic, Code |
| Ctrl+0 to Ctrl+3 | Text, Heading 1 to 3 |
| Alt+Enter | Show or hide the info panel |
| F2 | Rename note or folder |
| F9 | Show or hide the folders |

## How files are stored

- One note is one `.md` file. Folders are real folders. Images go in `attachments/`. Sketches are `.sketch` JSON files next to the notes that use them.
- No database is the source of truth. Any index Panna keeps (for search, previews and backlinks) can be deleted and rebuilt from the files.
- Panna never rewrites a file it didn't change, never adds hidden metadata to notes, and never moves files except when asked.

## GNOME guidelines checklist

Check every Panna release against this before it ships:

- Built only from libadwaita and GTK widgets as the component cards name; no custom title bar, colours or fonts.
- Works from 360 × 294 up, using the two NotesLayout breakpoints.
- Every action reachable by keyboard, every shortcut listed in the ShortcutsDialog, every icon-only button has a tooltip.
- Every custom widget (NoteBlocks, SketchCanvas) has accessible names and roles, so a screen reader can describe it.
- Text meets 4.5:1 contrast in light and dark. Dimmed Markdown symbols are decoration and may be lighter, but stay at 3:1 or more.
- Autosaves; no Save button and no "save changes?" question.
- Undo for trash, moves and renames instead of confirmations; AlertDialog only for deleting from Trash.
- Header capitalisation for titles, buttons and menu items; sentence case for descriptions, toasts and subtitles.
- Files through portals (`GtkFileDialog`, the document portal), so the Flatpak needs no full home folder access.
- Provides a GNOME Shell search provider, so notes appear in the Activities search.
- Remembers window size, pane widths and the last open note.
