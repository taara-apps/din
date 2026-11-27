# Toast

Short confirmations at the bottom of the window, with Undo when it makes sense. Widgets: `AdwToast` shown through the window's `AdwToastOverlay`.

## Rules

- Say what happened, in sentence case, past tense, no full stop: "Photo moved to trash", "3 songs added to Night Drive".
- Add one button at most, and it's almost always Undo.
- Default timeout (5 seconds). Never require the person to dismiss a toast.
- Several of the same kind merge: "5 photos moved to trash", not five toasts.
- Don't toast things the person can already see happen (a switch turning on), and never use a toast for an error the person must act on: use a banner (`AdwBanner`) or a status page.

## The consumer provides

The message and, if any, the button label and action.

## Tokens

`toast-bg` · `toast-fg` · `radius-toast` · `duration-normal` · `ease-emphasized`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
