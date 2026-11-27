# MediaGrid

Grids of albums, photos and other visual items. Widget: `GtkGridView` (it recycles cells, so it stays fast with thousands of items), inside a `GtkScrolledWindow`.

## Two styles

**Cards** for things with names (albums, artists, events): square art with `radius-cover` corners, then a bold title and a muted subtitle, each one line and ellipsized. Gaps: `gap-grid-row` between rows, `gap-grid-column` between columns.

**Tiles** for photos: square thumbnails cropped to fill, 3px gaps, no corners, no text. Group them under date headers ("Today", "Last Week", "March 2026").

## Rules

- Columns come from the window width (minimum cell about 112px for cards, 78px for photos). Never a fixed column count.
- Missing art shows a `fill-neutral` square with the item's symbolic icon, never a broken image.
- Click opens the item as a subpage (`AdwNavigationView`); right-click or long press opens a context menu; Ctrl+A or a Select button in the header bar enters selection mode.
- Load thumbnails off the main thread and show the placeholder until they arrive.

## The consumer provides

The model of items, and for each item its art, title and subtitle.

## Tokens

`grid-card-min` · `gap-grid-row` · `gap-grid-column` · `radius-cover` · `photo-tile-min` · `gap-photo` · `fill-neutral`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
