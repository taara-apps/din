# TrackList

The list of songs, the heart of Raag's library. Widget: `GtkColumnView` when there is room for columns, `GtkListView` with two-line rows when narrow.

## Columns

Number, Title, Artist, Album (wide windows only), Time, and a flat menu button that appears on hover. Numbers and times use the `.numeric` style class so digits line up.

## Rules

- The playing song shows a speaker icon in place of its number, in the accent colour, and its title in bold. Nothing else changes.
- Double-click or Enter plays. Single-click selects.
- Hover reveals the row's menu button; right-click opens the same menu (see ContextMenu).
- Click a column header to sort; click again to reverse. Remember the sort per view.
- Below 550sp: hide the column headers and switch to two-line rows (title, then artist and time in muted text).
- Lists with thousands of rows must stay smooth: always a list model with `GtkSignalListItemFactory`, never one widget per song.

## The consumer provides

The song model and which song is playing.

## Tokens

`label-secondary` · `link` · `menu-item-hover` · `radius-button` · `row-min-height`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
