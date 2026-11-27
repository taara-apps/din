# Search

Searching inside an app: the bar, grouped results and the no-results state. Widgets: `GtkSearchBar` with a `GtkSearchEntry`, revealed under the header bar.

## Rules

- The search button is a toggle in the header bar, left of the primary menu. Ctrl+F opens it too.
- Set the search bar's `key-capture-widget` to the window, so typing anywhere starts a search.
- Search as you type, after a short pause (`search-delay`). No Search button.
- Results replace the current page and are grouped by kind (Songs, Albums, Artists; Photos, Albums, People; Events), at most five per group with "Show All".
- No results: a compact StatusPage, "No Results" / "Try a different search."
- Escape clears the text, a second Escape closes the bar and returns to where the person was.
- Search covers the whole library, not just the page that was open.

## The consumer provides

What to search and how to group the results.

## Tokens

`entry-bg` · `entry-height` · `radius-button` · `focus-ring` · `link` · `card-bg` · `clamp-width`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
