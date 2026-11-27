# StatusPage

Full-page messages for empty, first-run, no-results and error states. Widget: `AdwStatusPage`.

## Recipe

- Icon: the app's own symbolic icon or the closest standard one, large and dimmed (the widget does this).
- Title: what is true now, in header capitalisation. "No Music Found", "No Results", "No Events Today".
- Description: one sentence on what to do next, in sentence case.
- Button: at most one, with `.pill` and `.suggested-action`, ending in "…" if it opens a dialog.

## Rules

- First run is an empty state, not a tour. No onboarding carousels.
- For no search results, use `.compact` and no button: "No Results" / "Try a different search."
- Errors say what happened and what the person can do, never an error code alone.
- Never show a status page and content at the same time.

## The consumer provides

Icon name, title, description and the optional action.

## Tokens

`status-icon-size` · `opacity-dim` · `label-secondary` · `button-height-pill` · `padding-pill-x`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
