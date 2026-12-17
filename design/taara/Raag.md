# Raag

Raag (राग, said "raag") is the melodic framework of Indian classical music. It is Taara's music player: your own music files, browsed by album, artist and song, played gaplessly, with playlists and a calm, lively player.

## Name and words

| Field | Text |
| --- | --- |
| Name | Raag |
| Summary (AppStream, 35 characters max) | Play your music |
| Developer | Taara |
| App ID | `io.github.taara_apps.Raag` |
| Keywords | music, player, songs, album, artist, playlist, flac, mp3 |
| Desktop categories | `AudioVideo;Audio;Player;` |

Description for AppStream and Flathub. List only what the current release does:

> Raag plays the music already on your computer. Browse by album, artist or song, make playlists, and listen without gaps between tracks. Your files stay where they are, and Raag works fully offline.

## Brand kit

| File | Use |
| --- | --- |
| `io.github.taara_apps.Raag.svg` (App icons group) | The app icon; also exported as PNG at 16, 24, 32, 48, 64, 128, 256 and 512px |
| `io.github.taara_apps.Raag-symbolic.svg` | Monochrome 16px icon for GNOME's symbolic contexts (media controls, search results) |
| `raag-wordmark.svg`, `raag-wordmark-on-dark.svg` | The name in Taara's stroke-and-circle letters |
| `raag-lockup.svg`, `raag-lockup-on-dark.svg` | Icon and wordmark together: README headers, the website |
| `raag-banner.png`, `raag-banner-dark.png` | 1280 × 640: GitHub social preview, website and announcement posts |

Raag's icon uses the shared Syahi tile (ink, `#2b2638` to `#1c1825`), a warm white `#f6f5f4` mark and one part in Taara gold `#f5c211`. Banners use a warm paper `#fbeedd` and a deep ember `#5c2d0e`. Inside the app, Raag uses the user's accent colour and never takes colours from cover art.

Flathub and GNOME Software banner colours (in the metainfo file):

```xml
<branding>
  <color type="primary" scheme_preference="light">#fbeedd</color>
  <color type="primary" scheme_preference="dark">#5c2d0e</color>
</branding>
```

## Which component goes where

Raag uses the shared components plus seven of its own (the Raag group).

| Part of the app | Component |
| --- | --- |
| Window, sidebar, player | AppWindow, RaagLayout, Sidebar |
| All, Mixes, Albums, Artists | ToggleGroup (round) |
| Album grid | MediaGrid (cards) |
| Songs | TrackList |
| Album page | DetailHeader, TrackList |
| Artist page | ArtistPage |
| Player bar | NowPlayingBar |
| Full player | FullPlayer |
| Up next | QueuePanel |
| Add to playlist | PlaylistPicker |
| Right-click on songs and albums | ContextMenu |
| Several songs at once | SelectionMode |
| Edit song details | TagEditor |
| Search | Search |
| Music folders | PreferencesDialog with LibrarySources |
| First run, no music | StatusPage: "No Music Found" with Add Folder… |
| Scanning a large library | Progress |
| Folder missing | Banner: "Music folder not found" with Choose Folder… |
| Dropping music on the window | DropTarget: "Drop to Add Music" |
| Removing, reordering, editing | Toast with Undo |
| Shortcuts list | ShortcutsDialog |
| About | AboutDialog, developer "Taara" |

## Keyboard shortcuts

The shared shortcuts in Layout and Components apply. Raag adds:

| Shortcut | Action |
| --- | --- |
| Space | Play or pause (when not typing) |
| Ctrl+Left, Ctrl+Right | Previous, next song |
| Left, Right | Seek back or forward 10 seconds (in the full player) |
| Ctrl+Up, Ctrl+Down | Volume up, down |
| Ctrl+S | Shuffle on or off |
| Ctrl+R | Repeat: off, all, one |
| Ctrl+L | Show or hide the queue |
| Ctrl+1 to Ctrl+4 | All, Mixes, Albums, Artists |
| Ctrl+Shift+N | New Playlist |
| F9 | Show or hide the sidebar |

## Playback

- GStreamer, with gapless playback between tracks and ReplayGain (By Album, By Track or Off in Preferences).
- MPRIS, so GNOME's media controls, the lock screen and keyboard media keys work, and always agree with the app.
- The queue, position and playback modes are saved and restored on next launch (paused, never auto-playing).
- Raag asks to keep playing in the background (Background portal) when the window is closed while music plays.

## How data is stored

- Music files are never moved, renamed or changed, except tags the person edits in the TagEditor.
- The library index is a cache in Raag's data folder, rebuilt from the music folders whenever needed.
- Playlists are `.m3u8` files in Raag's data folder, exportable to any folder.
- Cover art comes from the files' tags or a `cover.jpg` / `folder.jpg` next to them; artist images from `artist.jpg`. Raag never downloads anything.

## Motion

Raag should feel alive, within GNOME's style: the bottom sheet springs open, cover art cross-fades on song changes, the play button morphs between play and pause, and queue rows slide when reordered. Use `AdwSpringAnimation` and `AdwTimedAnimation` only, keep each under about 300ms, and turn them off when the system's reduced-motion setting is on.

## GNOME guidelines checklist

Check every Raag release against this before it ships:

- Built only from libadwaita and GTK widgets as the component cards name; no custom title bar, colours from cover art, or custom fonts.
- Works from 360 × 294 up, using the RaagLayout breakpoints.
- Every action reachable by keyboard; every shortcut listed in the ShortcutsDialog; every icon-only control has a tooltip and an accessible name that includes its state.
- Text meets 4.5:1 contrast in light and dark.
- Undo instead of confirmations for playlist and queue changes; tag edits can be undone.
- Header capitalisation for titles, buttons and menu items; sentence case for descriptions and toasts.
- Files through portals; the Flatpak reads only the music folders the person chose (plus `xdg-music` read-only).
- MPRIS works with GNOME's media controls and media keys.
- Smooth with 50,000 songs: list models and background scanning, never one widget per song.
- Animations respect reduced motion.
- Remembers window size, section, queue and playback position.
