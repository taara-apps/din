# Tokens

Taara's tokens come in three layers, the way Apple's system colours do. A component never reaches past its own layer: buttons use button tokens, button tokens point to semantic roles, and semantic roles point to the palette. Change a role once and every component that uses it follows; change one component's token and nothing else moves.

```
Palette           blue-4, light-1, dark-4 …          raw GNOME colours, never used directly in a component
  ↓
Semantic roles    label, bg-window, accent-bg …      what a colour means, in light and dark
  ↓
Component tokens  button-suggested-bg, row-min-height, toast-bg …   where it is used
```

## Naming

- Palette: `<hue>-<1 to 5>`, the GNOME HIG palette (`blue-1` lightest to `blue-5` darkest; `light-1` white to `dark-5` black).
- Semantic roles: `bg-*` for backgrounds, `label` and `label-secondary` for text, `fill-*` for control fills, `separator`, `accent-*`, `destructive-bg`, `success`, `warning`, `error`, `focus-ring`, `scrim`, `osd-bg`, and `on-*` for what sits on a fill.
- Component tokens: `<component>-<part>[-<state>]`, for example `button-suggested-bg`, `switch-knob-on`, `toggle-selected-fg`, `header-bar-height`, `radius-cover-large`.
- Sizes, radii, spacing, shadows, durations, easing and opacity follow the same pattern: a small scale (`space-1`, `radius-sm`) and component tokens (`padding-row-x`, `radius-card`, `shadow-popover`, `duration-normal`).

Each component card ends with a Tokens line listing exactly the tokens it uses.

## Semantic roles and libadwaita

Inside apps, libadwaita owns these values and follows the user's dark style and accent colour. An app that wears the Taara UI kit gets the kit's values instead, through the same variables, so the table holds for both. Each semantic role maps to a libadwaita CSS variable. Custom-drawn widgets (CalendarView, WeekView, SketchCanvas, NoteBlocks) use the libadwaita variable on the right, never a hex value.

| Taara role | libadwaita in apps |
| --- | --- |
| `bg-window` | `var(--window-bg-color)` |
| `bg-view` | `var(--view-bg-color)`, `var(--card-bg-color)` |
| `bg-sidebar` | `var(--sidebar-bg-color)` |
| `label` | `var(--window-fg-color)`, `var(--view-fg-color)` |
| `label-secondary` | the `.dim-label` style class, `var(--dim-opacity)` |
| `separator` | `var(--border-color)` |
| `accent-bg`, `on-accent`, `accent-text` | `var(--accent-bg-color)`, `var(--accent-fg-color)`, `var(--accent-color)` |
| `destructive-bg` | `var(--destructive-bg-color)` |
| `success`, `warning`, `error` | `var(--success-color)`, `var(--warning-color)`, `var(--error-color)` |
| `opacity-disabled` | `var(--disabled-opacity)` |
| `radius-window` | `var(--window-radius)` |

Check the exact variable names against the libadwaita version you build with; they arrived in libadwaita 1.6.

## Where the tokens are used directly

- The component previews in this design system (through `components/bundle.css`).
- The Taara website and README banners (`tokens.css`, generated from `tokens.json`).
- Abhi, the GNOME Shell extension, where libadwaita isn't available: its stylesheet uses the component tokens' values, with the shell's own accent colour in place of `accent-bg`.

## Rules

- Add a component token when a component needs a value; point it at a semantic role. Add a semantic role only for a new meaning, never for one component.
- Never use a palette token or a hex value in a component. If no role fits, the role is missing: add it here first.
- Every text role meets 4.5:1 contrast on the backgrounds its note names, in both themes; icons and large text 3:1.
- Durations and easing apply only when the system allows animations; with reduced motion, changes happen instantly.
