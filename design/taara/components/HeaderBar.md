# HeaderBar

The bar at the top of every page, with the same things in the same places in every app. Widget: `AdwHeaderBar` inside `AdwToolbarView`.

## Where things go

| Position | Top-level page | Subpage | Selection mode |
| --- | --- | --- | --- |
| Start (left) | Sidebar toggle, when the sidebar can collapse | Back button (added for you by `AdwNavigationView`) | Cancel |
| Centre | Page or app title, or an `AdwViewSwitcher` | Item title, optional subtitle via `AdwWindowTitle` | "N Selected" |
| End (right) | Primary menu (always last), then Search, then one page action | One primary action for the item | Destructive or bulk actions |

Read the end side from the right edge: the primary menu is always the rightmost button, search sits next to it.

## Primary menu

A `GtkMenuButton` with the `open-menu-symbolic` icon and `primary: true` (so F10 opens it). Its last section is always, in this order:

1. Preferences (Ctrl+,)
2. Keyboard Shortcuts (Ctrl+?)
3. About *App Name*

App-specific items (Import Music…, Show Hidden Albums) go in a section above.

**Donate to Taara** is not in this menu: it is a link in the About dialog (see AboutDialog).

## Rules

- At most three buttons per side. Anything else goes in the primary menu.
- Icon-only buttons are flat and need a tooltip. Text buttons use header capitalisation ("Add Folder").
- At most one `suggested-action` button in a header bar, and only on subpages or dialogs.
- Never put a search entry permanently in the header bar. Search is a toggle button that reveals a `GtkSearchBar` below it; Ctrl+F does the same.

## The consumer provides

The title, the page actions, and the app-specific menu section.

## Tokens

`header-bar-bg` · `header-bar-fg` · `header-bar-height` · `button-height` · `control-min-width` · `gap-linked`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
