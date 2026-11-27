# NoteEditor

Where you write: Markdown that styles itself as you type. Widget: a `GtkSourceView` 5 with the Markdown language, spell checking through libspelling, inside a `GtkScrolledWindow`.

## How text looks

- The text is the Markdown file itself. Headings, bold, italic, code and links are styled in place; the Markdown symbols (`#`, `**`, `[[ ]]`) stay visible but dimmed, so nothing is hidden or converted.
- Checklists (`- [ ]`) show a real checkbox that toggles the text.
- The text column is clamped to about 620px and centred, with the view background (`bg-view`).
- Body text uses the document font from GNOME's settings (Adwaita Sans by default); code uses the monospace font.

## Rules

- Autosave about a second after typing stops, and when switching notes or closing. The header subtitle says "Saved". Never a Save button, never a "save changes?" question.
- Undo and Redo (Ctrl+Z, Ctrl+Shift+Z) survive autosave within a session.
- Find in this note with Ctrl+F (a `GtkSearchBar` above the text, with Replace); search all notes with Ctrl+Shift+F.
- Spelling errors are underlined; right-click offers corrections. Spell checking follows the system language and can be turned off in Preferences.
- A word count sits quietly at the bottom right, and can be hidden in Preferences.
- If the file changes on disk while open, reload it silently when there are no unsaved edits; otherwise show a Banner: "This note changed on disk" with "Reload".

## The consumer provides

The note file; the editor reads and writes it as plain Markdown.

## Tokens

`bg-view` · `label` · `editor-width` · `opacity-markdown-symbols` · `link` · `fill-neutral` · `error` · `accent-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
