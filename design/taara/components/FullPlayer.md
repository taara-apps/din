# FullPlayer

The full player that opens from the bottom bar. It is the sheet of the window's `AdwBottomSheet`; controls are GTK widgets (`GtkScale` for seek and volume, `GtkButton` for the rest).

## Layout, top to bottom

1. The sheet's drag handle (the bottom sheet draws it; drag down or press Escape to close).
2. Cover art, large and rounded (`radius-cover-large`), with a soft cross-fade when the song changes.
3. Title (`.title-2`), then artist and album in muted text. Clicking the artist or album closes the sheet and opens that page.
4. Seek bar with elapsed time and remaining time in tabular figures.
5. Controls: Shuffle, Previous, Play/Pause (the only `suggested-action`, large and circular), Next, Repeat (off, all, one). Shuffle and Repeat use `.flat` and show their state with the accent when on.
6. Volume slider, then Lyrics (when the file has them) and Queue (opens QueuePanel).

## Rules

- Everything has a shortcut: Space play/pause, Ctrl+Left and Ctrl+Right previous and next, Left and Right seek 10 seconds, Ctrl+S shuffle, Ctrl+R repeat, Ctrl+Up and Ctrl+Down volume.
- Every icon-only control has a tooltip and an accessible name that includes its state ("Shuffle, on").
- No colours pulled from the cover art into the interface; the window keeps libadwaita's colours.
- On wide windows the sheet is centred with a maximum width; on narrow windows it fills the window.

## The consumer provides

The current song, position, duration and playback modes.

## Tokens

`dialog-bg` · `radius-dialog` · `cover-size-player` · `radius-cover-large` · `progress-track` · `button-suggested-bg` · `duration-slow`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
