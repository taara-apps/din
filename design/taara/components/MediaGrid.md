# MediaGrid

Grids of albums, photos and other visual items. Widget: `GtkGridView` (it recycles cells, so it stays fast with thousands of items), inside a `GtkScrolledWindow`.

## Two styles

**Cards** for things with names (albums, artists, events): square art with `radius-md` corners, then a bold title and a muted subtitle, each one line and ellipsized. Gap 18px between rows, 12px between columns.

**Tiles** for photos: square thumbnails cropped to fill, 3px gaps, no corners, no text. Group them under date headers ("Today", "Last Week", "March 2026").

## Rules

- Columns come from the window width (minimum cell about 112px for cards, 78px for photos). Never a fixed column count.
- Missing art shows a `surface-300` square with the item's symbolic icon, never a broken image.
- Click opens the item as a subpage (`AdwNavigationView`); right-click or long press opens a context menu; Ctrl+A or a Select button in the header bar enters selection mode.
- Load thumbnails off the main thread and show the placeholder until they arrive.

## The consumer provides

The model of items, and for each item its art, title and subtitle.
