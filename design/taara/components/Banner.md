# Banner

A strip under the header bar for a state that lasts and needs action. Widget: `AdwBanner`, placed as a top bar of the `AdwToolbarView` under the header bar.

## When to use

Something stays wrong or unusual until the person does something: the music folder is missing, a calendar account needs signing in again, the app is offline and showing cached events.

## Rules

- Title: what is true, in sentence case, no full stop. "Music folder not found".
- One button with the fix, in header capitalisation. "Choose Folder…", "Sign In…".
- Hide it as soon as the state is fixed. Never let it be dismissed while the problem remains.
- One banner at a time. Not for confirmations (Toast) or questions (AlertDialog).

## The consumer provides

The title, the button label and its action, and when to reveal it.

## Tokens

`banner-bg` · `label` · `button-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
