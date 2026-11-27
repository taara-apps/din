# NowPlayingBar

The playback bar at the bottom of Raag, and any Taara app that plays media. Widget: `AdwBottomSheet`, with the bar as its `bottom-bar` and the full player as its sheet.

## Layout

- Left: cover art (`cover-size-small`, `radius-cover-small`), then title (bold) and artist (muted) on two lines, ellipsized.
- Right: previous, play/pause, next. Play/pause is the only `suggested-action` and the only `circular` large button.
- A thin progress line runs along the top edge of the bar.
- Clicking the bar (not a button) opens the sheet with the full player: large art, seek bar, volume, queue.
- The bar only appears once something has been played. Never show an empty player.

## Rules

- Space toggles play and pause when focus is not in a text field.
- Raag registers with MPRIS so GNOME's media controls and keyboard media keys work. The bar and the system controls always agree.
- On narrow windows hide previous and next; keep play/pause.

## The consumer provides

The current item (art, title, subtitle), playback state and position.

## Tokens

`player-bg` · `player-bar-height` · `cover-size-small` · `radius-cover-small` · `progress-track` · `progress-fill` · `button-suggested-bg` · `duration-normal`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
