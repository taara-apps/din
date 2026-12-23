# Layout and Components

Every Taara app is built from the same libadwaita widgets, placed in the same spots. Someone who has used Raag should know where everything is in Yaad and Din without looking. GNOME's design guidelines already define how each widget behaves; this section decides which one Taara uses for each job and where it goes.

## The skeleton

```
AdwApplicationWindow
└─ AdwToastOverlay
   └─ AdwToolbarView
      ├─ AdwHeaderBar            start: sidebar toggle or back · centre: title or view switcher · end: page action, search, primary menu
      ├─ content                 AdwNavigationSplitView, AdwViewStack or AdwClamp
      └─ bottom bar (optional)   AdwViewSwitcherBar when narrow, or the NowPlayingBar
```

The component cards show each part, grouped as Structure (AppWindow, HeaderBar, Sidebar, ViewSwitcher, NowPlayingBar), Content (BoxedList, MediaGrid, TrackList, DetailHeader, Search, PhotoViewer, CalendarView, StatusPage), Actions (Buttons, ToggleGroup, ContextMenu, SelectionMode), Feedback (Toast, Banner, Progress, Reminder, DropTarget) Dialogs (AlertDialog, FormDialog, PreferencesDialog, ShortcutsDialog, AboutDialog), Panna's own (NotesLayout, FolderTree, NoteList, NoteEditor, FormatMenu, NoteBlocks, LinksPanel, SketchCanvas, QuickOpen; see the Panna section) Din's own (DinLayout, CalendarList, WeekView, AgendaView, EventPopover, DateTimePicker, RepeatEditor, CalendarSources; see the Din section) and Raag's own (RaagLayout, FullPlayer, QueuePanel, ArtistPage, PlaylistPicker, TagEditor, LibrarySources; see the Raag section).

## Where things always go

| Thing | Place | Widget |
| --- | --- | --- |
| App settings | Primary menu → Preferences (Ctrl+,) | AdwPreferencesDialog |
| Keyboard shortcuts | Primary menu → Keyboard Shortcuts (Ctrl+?) | AdwShortcutsDialog |
| Help | Primary menu → Help (F1), when the app has a guide | Opens the guide on the app's website with GtkUriLauncher |
| Donate | About *App* → Donate to Taara (under Report an Issue) | A row added to AdwAboutDialog's main page, opens `https://ko-fi.com/taaraapps` with GtkUriLauncher |
| About and credits | Primary menu → About *App* (last item) | AdwAboutDialog |
| Primary menu | Rightmost button of the content header bar | GtkMenuButton, `primary` |
| Search | Button left of the primary menu, reveals a search bar (Ctrl+F) | GtkSearchBar + GtkSearchEntry |
| Back | Leftmost in the header bar on subpages | AdwNavigationView (automatic) |
| Sections (2 to 5, fixed) | Header bar centre, bottom bar when narrow | AdwToggleGroup (`.round`) + AdwViewSwitcherBar |
| View modes and filters | Header bar centre, or above the content | AdwToggleGroup (`.round`) |
| Sections (many, or user-made) | Sidebar | AdwNavigationSplitView |
| Add a new item | Header bar start of the sidebar, or end of the content header | Flat button, `list-add-symbolic` |
| Confirmations | Bottom of the window | AdwToast |
| Empty and error states | The whole content area | AdwStatusPage |
| Persistent warnings ("Library folder missing") | Under the header bar | AdwBanner |
| Actions on one item | Right-click, long press, or the row's menu button | GtkPopoverMenu |
| Actions on many items | Action bar at the bottom in selection mode | GtkActionBar |
| Background work | A progress row at the top of the content | GtkProgressBar |
| Creating or editing one thing | Dialog with Cancel and Add in its header bar | AdwDialog |

## The three apps

| | Raag | Yaad | Din |
| --- | --- | --- | --- |
| Navigation | Sidebar: Songs, Albums, Artists, Playlists | View switcher: Photos, Albums, People | Sidebar: list of calendars |
| Main view | All, Mixes, Albums, Artists filter (ToggleGroup) over the album grid and song list | Photo grid (MediaGrid tiles) by date | Month, Week, Agenda via an AdwToggleGroup in the header |
| Item page | Album page with track list | Photo viewer, details in a side panel | Event dialog (AdwDialog) |
| Bottom bar | NowPlayingBar | View switcher bar when narrow | None |
| Empty state | "No Music Found" + Add Folder… | "No Photos Found" + Add Folder… | "No Events Today" |

## Sizes and breakpoints

- Default window size 900 × 640. Every app must work at 360 × 294.
- Two breakpoints, the same in every app (`AdwBreakpoint` conditions):
  - `max-width: 550sp`: collapse the sidebar into pages, move the view switcher to the bottom bar.
  - `max-width: 400sp`: hide secondary header buttons (move them into the primary menu), drop previous and next from the NowPlayingBar.
- Lists and settings sit in an `AdwClamp` with maximum size 600.
- Use the 6px spacing scale: 6 between linked buttons, 12 widget margins, 18 between groups, 24 page margins on small windows, 36 on wide ones.

## Keyboard shortcuts in every app

| Shortcut | Action |
| --- | --- |
| Ctrl+F | Search |
| Ctrl+, | Preferences |
| Ctrl+? | Keyboard Shortcuts |
| F1 | Help, when the app has a guide |
| Ctrl+W | Close the window |
| Ctrl+Q | Quit |
| F9 | Show or hide the sidebar |
| F10 | Open the primary menu |
| Ctrl+A | Select all (grids and lists) |
| Delete | Move selected items to trash, with an Undo toast |
| Escape | Leave selection mode, close search, close dialogs |

## Icons

- Use symbolic icons everywhere in the interface: single-colour, 16px, drawn by the theme so they follow light and dark.
- Look up the standard name first with the Icon Library app (`org.gnome.design.IconLibrary`): `open-menu-symbolic`, `system-search-symbolic`, `list-add-symbolic`, `user-trash-symbolic`, `media-playback-start-symbolic`, `view-more-symbolic`, `go-previous-symbolic`.
- When no standard icon fits, copy one from Icon Library into the app's resources (`/io/github/taara_apps/<App>/icons/scalable/actions/`), or draw a new one on the same 16px grid with Symbolic Preview. Never use a full-colour icon inside the interface.
- The same action has the same icon in every Taara app.
- The app icon follows the App icons rules in the brand book; symbolic app icons (`<app-id>-symbolic.svg`) carry no brand trait.

## What never changes

- No custom title bars. Window colours, fonts and accent colours come from libadwaita or, in an app that wears it, the Taara UI kit; never from the app itself.
- One `suggested-action` button visible at a time.
- Every switch between views, sections or filters is a round toggle group.
- Undo instead of "Are you sure?" whenever the action can be undone.
- Every icon-only button has a tooltip.
- `components/bundle.css` only draws the mockups on these cards and on the website, using the component tokens. Apps never load it: they use the real widgets.
