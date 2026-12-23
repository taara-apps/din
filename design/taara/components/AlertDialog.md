# AlertDialog

A question that needs an answer before something that can't be undone. Widget: `AdwAlertDialog`.

## Recipe

- Heading: the question, naming the thing and how many. "Delete 3 Photos?", "Discard Changes?"
- Body: one sentence on the consequence.
- Responses: Cancel first (last when they are stacked), then the action, named with the same verb as the heading ("Delete", never "Yes" or "OK"). Mark the action `destructive` when it destroys something, `suggested` otherwise.
- Set Cancel as the close response so Escape is always safe.

## Rules

- If the action can be undone, don't ask: do it and show a Toast with Undo.
- Never more than three responses, with one exception: changing, moving or deleting a repeating event asks which ones with four, stacked: "Delete This Event", "Delete This and Following Events", "Delete All Events", Cancel. Each names the whole action. Leave out "This and Following" on the first of the series, where it means the same as all.
- Never use an alert for information only. That's a Toast or a Banner.

## The consumer provides

Heading, body, responses and what each response does.

## Tokens

`dialog-bg` · `scrim` · `radius-dialog` · `alert-width` · `padding-dialog` · `button-height-dialog` · `button-destructive-bg` · `shadow-dialog`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
