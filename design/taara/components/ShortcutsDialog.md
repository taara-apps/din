# ShortcutsDialog

The list of keyboard shortcuts, opened from the primary menu or Ctrl+?. Widget: `AdwShortcutsDialog`, defined in a `shortcuts-dialog.ui` file.

## Rules

- Section order: General first (the shared shortcuts in Layout and Components), then the app's own sections (Playback, Library; Viewing, Editing; Navigation, Events).
- Titles use the same words as the menu items and buttons they trigger.
- Only list shortcuts that exist. Update it in the same change that adds a shortcut.
- Use the standard GNOME combinations before inventing new ones, and never reuse a standard combination for something else.

## The consumer provides

The `.ui` file with sections, titles and accelerators.

## Tokens

`dialog-bg` · `radius-dialog` · `dialog-width` · `card-bg` · `separator`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
