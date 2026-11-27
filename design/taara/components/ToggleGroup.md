# ToggleGroup

Taara's switch: a round segmented control for views, sections and filters. Widget: `AdwToggleGroup` with the `.round` style class, one `AdwToggle` per option.

## Where it's used

| Use | Example | Size |
| --- | --- | --- |
| Top-level sections in the header bar | Yaad: Photos, Albums, People (see ViewSwitcher) | Compact, in the header |
| View modes in the header bar | Din: Month, Week, Agenda | Compact, in the header |
| Filters at the top of a page | Raag: All, Mixes, Albums, Artists | Regular, left-aligned above the content |
| Two ways to show the same items | Grid and List | Compact, icons with labels or icons only with tooltips |

## Look

A pill-shaped track in the neutral fill with a hairline border; the selected option is a raised pill (`toggle-selected`) with `label` text, the others in `label-secondary`. No accent colour: the selection is shown by the raised pill, so it stays calm next to the one blue button.

## Rules

- Always `.round`. Never the square default, never `.flat`, never custom CSS.
- Two to five options, one word each in header capitalisation. More than five: a dropdown (`AdwComboRow` or a `GtkDropDown`) or a Sidebar.
- Exactly one option is always selected. For on/off choices use a switch row instead.
- Changing the option takes effect at once and is remembered between launches.
- Keyboard: Tab focuses the group, Left and Right move the selection.

## The consumer provides

The options (name, label, optional icon) and what happens when the active one changes.

## Tokens

`toggle-track` · `toggle-selected` · `toggle-fg` · `toggle-selected-fg` · `button-height` · `toggle-height-compact` · `radius-toast` · `shadow-raised` · `duration-fast`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
