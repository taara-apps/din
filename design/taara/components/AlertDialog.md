# AlertDialog

A question that needs an answer before something that can't be undone. Widget: `AdwAlertDialog`.

## Recipe

- Heading: the question, naming the thing and how many. "Delete 3 Photos?", "Discard Changes?"
- Body: one sentence on the consequence.
- Responses: Cancel first, then the action, named with the same verb as the heading ("Delete", never "Yes" or "OK"). Mark the action `destructive` when it destroys something, `suggested` otherwise.
- Set Cancel as the close response so Escape is always safe.

## Rules

- If the action can be undone, don't ask: do it and show a Toast with Undo.
- Never more than three responses.
- Never use an alert for information only. That's a Toast or a Banner.

## The consumer provides

Heading, body, responses and what each response does.

## Tokens

`dialog-bg` · `scrim` · `radius-dialog` · `alert-width` · `padding-dialog` · `button-height-dialog` · `button-destructive-bg` · `shadow-dialog`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
