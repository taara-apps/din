# DetailHeader

The top of an album, artist, photo album or calendar page. Built from plain GTK boxes inside the page's scrolled window, so it scrolls away with the content.

## Layout

- Art on the left: `cover-size-detail` square, `radius-cover` (artists: a circle).
- Text on the right, aligned to the bottom of the art: a small kind label (`.caption-heading`, muted), the name (`.title-1`), the creator and year (muted), then counts (`.caption`, muted).
- Actions under the text: the main action as a `.pill` `.suggested-action` button, a second pill button, then a circular flat menu button.
- The header bar above stays empty in the middle until the name scrolls out of view, then shows the name as its title.

## Rules

- Below 550sp, stack the art above the text and centre everything.
- One suggested action only (Play for albums, Slideshow for photo albums).
- Counts are facts, not decoration: "8 songs · 46 minutes", "124 photos".

## The consumer provides

Art, kind, name, subtitle, counts and the actions.

## Tokens

`cover-size-detail` · `radius-cover` · `button-height-pill` · `button-suggested-bg` · `margin-page`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
