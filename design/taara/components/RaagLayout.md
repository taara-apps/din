# RaagLayout

Raag's window: library sidebar, the chosen view, and the player along the bottom. Widgets: an `AdwNavigationSplitView` for the sidebar and pages, inside an `AdwBottomSheet` whose bottom bar is the NowPlayingBar and whose sheet is the FullPlayer.

## Widget tree

```
AdwApplicationWindow
└─ AdwToastOverlay
   └─ AdwBottomSheet                   bottom bar: NowPlayingBar · sheet: FullPlayer
      └─ AdwOverlaySplitView           (queue as end sidebar, see QueuePanel)
         └─ AdwNavigationSplitView
            ├─ sidebar: AdwToolbarView ─ header: "Raag" ─ Library and Playlists (Sidebar)
            └─ content: AdwNavigationView
               └─ AdwToolbarView ─ header: All/Mixes/Albums/Artists (round ToggleGroup) · Search · primary menu
                                 ─ MediaGrid or TrackList; album and artist pages pushed on top
```

## Breakpoints

| Window width | What changes |
| --- | --- |
| `max-width: 860sp` | The queue panel slides over the content instead of pushing it |
| `max-width: 550sp` | The sidebar collapses into the first page; the toggle group shortens to icons with tooltips |
| `max-width: 400sp` | The NowPlayingBar drops previous and next |

## Rules

- The player bar appears only after something has played, and stays across every page.
- Album and artist pages push onto the navigation view with a back button; the toggle group stays on the top-level page only.
- Remember the last section, window size and sidebar state.
- Motion: use libadwaita's `AdwSpringAnimation` and `AdwTimedAnimation` for the sheet, cover changes and the play button, so the app feels alive without custom effects. Respect the system's reduced-motion setting.

## The consumer provides

The library, the current queue and playback state.

## Tokens

`sidebar-bg` · `player-bg` · `player-bar-height` · `sidebar-width` · `duration-normal` · `ease-emphasized`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
