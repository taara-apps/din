# ViewSwitcher

Top-level sections of an app, as a round toggle group in the header bar that becomes a bar at the bottom on narrow windows. Widgets: `AdwViewStack` for the pages, an `AdwToggleGroup` with the `.round` style class in the header bar, and `AdwViewSwitcherBar` at the bottom when narrow.

## When to use

Two to five fixed sections that are equally important, like Yaad's Photos, Albums and People. More than five, or user-made collections: use a Sidebar.

## How to build it

- Put the `AdwToggleGroup` in the header bar's title position, one `AdwToggle` per page, each toggle's `name` the same as its page's name in the `AdwViewStack`.
- Bind the group's `active-name` to the stack's `visible-child-name` in both directions, so clicking a toggle changes the page and changing the page moves the toggle.
- Add an `AdwBreakpoint` at `max-width: 550sp` that hides the toggle group and reveals the `AdwViewSwitcherBar` in the `AdwToolbarView` bottom bar (icons and labels).

## Rules

- Labels only in the header (one word, header capitalisation); the bottom bar adds each page's symbolic icon.
- The first toggle is where the app opens. Remember the last section between launches.
- Every switch between views, sections or filters in a Taara app looks like this. See ToggleGroup.

## The consumer provides

The pages, each with a name, title and icon.

## Tokens

`toggle-track` · `toggle-selected` · `toggle-fg` · `toggle-selected-fg` · `toggle-height-compact` · `radius-toast` · `shadow-raised`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
