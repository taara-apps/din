# BoxedList

Rows of settings or details in a rounded card, the main way Taara apps show forms and properties. Widget: `GtkListBox` with the `.boxed-list` style class, filled with libadwaita rows.

## Which row

| Need | Row |
| --- | --- |
| Opens a page or dialog | `AdwActionRow` with `activatable` and a `go-next-symbolic` suffix |
| On/off setting | `AdwSwitchRow` |
| Pick one of a few options | `AdwComboRow` |
| A number | `AdwSpinRow` |
| Short text input | `AdwEntryRow` (password: `AdwPasswordEntryRow`) |
| An action that belongs with the list | `AdwButtonRow` |
| Optional extra options | `AdwExpanderRow` |

## Rules

- Group related rows under an `AdwPreferencesGroup` with a title in header capitalisation; add a description only when the title isn't enough.
- Titles in header capitalisation, subtitles in sentence case. Subtitles explain, they don't repeat the title.
- A switch takes effect immediately. Never pair rows with a separate Save button.
- Keep lists inside an `AdwClamp` so they never stretch across a wide window.
- Use `.boxed-list` for settings and properties. Use `.navigation-sidebar` for sidebars and plain `GtkListView` for long content lists (songs, events).

## The consumer provides

Row titles, subtitles, and the state or action behind each row.

## Tokens

`card-bg` · `card-border` · `radius-card` · `row-min-height` · `padding-row-x` · `padding-row-y` · `row-subtitle` · `switch-track` · `switch-track-on` · `switch-knob` · `switch-knob-on` · `switch-width` · `switch-height` · `gap-group` · `clamp-width`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
