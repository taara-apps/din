# Sidebar

A sidebar for moving between sections and collections in library apps. Widget: `AdwNavigationSplitView`, sidebar list styled with `.navigation-sidebar`.

## When to use

Use it when the app has more than five places to go, or user-made collections (playlists, albums, calendars). Raag and Yaad use it; Din uses it for the list of calendars.

Use a ViewSwitcher instead when there are two to five fixed sections and nothing user-made.

## Layout

- The sidebar has its own header bar showing the app name, nothing else. The primary menu and search live in the content pane's header bar.
- Rows are an icon plus a label. Section titles (Library, Playlists) are small bold muted text.
- Sidebar width: let `AdwNavigationSplitView` size it (min 180, max 280).
- Below 550sp wide (an `AdwBreakpoint` with `max-width: 550sp`) set `collapsed` to true: the sidebar becomes the first page and the back button returns to it.
- Toggle with F9 when the sidebar can be hidden.

## Don't

Don't put actions (Add Playlist) as rows inside the list; put an add button in the sidebar's header bar end, or in the primary menu.

## The consumer provides

The sections, the rows with symbolic icons, and the page each row opens.

## Tokens

`sidebar-bg` · `sidebar-row-selected-bg` · `sidebar-width` · `sidebar-width-min` · `sidebar-width-max` · `icon-size`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
