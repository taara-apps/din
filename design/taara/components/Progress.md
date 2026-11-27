# Progress

Showing that something is happening, without stopping the person. Widgets: `AdwSpinner` for short waits, `GtkProgressBar` for long tasks with a known end.

## Which one

| Wait | Show |
| --- | --- |
| Under a second | Nothing |
| A few seconds, nothing to show yet | `AdwSpinner` centred in the content (or `AdwSpinnerPaintable` in a StatusPage with a title like "Loading Library") |
| Long task, app still usable | A row at the top of the content with what is happening, a count, a progress bar and Stop |
| Long task inside a button | The button's label swaps to an `AdwSpinner` until it finishes |

## Rules

- Never block the whole window for a long task. The library scan, photo import and calendar sync all run in the background while the person keeps using what is already there.
- Say what is happening and how much is done ("1,240 songs found"), not "Please wait".
- Progress bars only when the end is known. Otherwise a spinner.
- When a long task finishes, remove the row; show a Toast only if the result is not already visible.

## The consumer provides

The task's name, its count or fraction, and how to stop it.

## Tokens

`progress-track` · `progress-fill` · `label-secondary`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
