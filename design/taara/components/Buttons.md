# Buttons

Button styles and when to use each. Widget: `GtkButton` with libadwaita style classes.

| Style class | Use |
| --- | --- |
| (none) | Ordinary actions and Cancel |
| `.suggested-action` | The one main action in a dialog or view: Add, Save, Play. At most one visible at a time |
| `.destructive-action` | Deletes or removes something that can't be undone easily. Usually in an `AdwAlertDialog` |
| `.flat` | Icon buttons in header bars and toolbars |
| `.circular` | Media controls and small floating buttons |
| `.pill` | The single button on a status page or a first-run screen |

## Rules

- Labels are verbs in header capitalisation: "Add Folder", not "OK" or "Folder".
- End with "…" only when the button opens something that needs more input before the action happens.
- Icon-only buttons always get a tooltip with the same words a label would have.
- Prefer Undo over confirmation: move to trash with an Undo toast; only ask first (AlertDialog) when the action can't be undone.
- Never colour a button with anything but these classes.

## The consumer provides

The label or icon, the tooltip, and the action.

## Tokens

`button-bg` · `button-fg` · `button-suggested-bg` · `button-suggested-fg` · `button-destructive-bg` · `button-destructive-fg` · `button-height` · `button-height-pill` · `control-min-width` · `padding-button-x` · `padding-pill-x` · `radius-button` · `radius-pill` · `focus-ring`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
