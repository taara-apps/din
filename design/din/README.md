# Din

Din (दिन, said "dinn") means day in Hindi and Urdu. It is Taara's calendar: calendars kept as plain `.ics` files on your computer, with month, week and agenda views, repeating events and reminders.

## Name and words

| Field | Text |
| --- | --- |
| Name | Din |
| Summary (AppStream, 35 characters max) | Plan your days |
| Developer | Taara |
| App ID | `io.github.taara_apps.Din` |
| Keywords | calendar, events, agenda, schedule, reminder, planner |
| Desktop categories | `Office;Calendar;` |

Description for AppStream and Flathub. List only what the current release does:

> Din keeps your calendars on your computer as standard iCalendar files, so they work with every other calendar app. See your month, week or upcoming agenda at a glance, set events that repeat, and get a reminder before they start.

## Brand kit

| File | Use |
| --- | --- |
| `io.github.taara_apps.Din.svg` (App icons group) | The app icon; also exported as PNG at 16, 24, 32, 48, 64, 128, 256 and 512px |
| `io.github.taara_apps.Din-symbolic.svg` | Monochrome 16px icon for GNOME's symbolic contexts (notifications, search results) |
| `din-wordmark.svg`, `din-wordmark-on-dark.svg` | The name in Taara's stroke-and-circle letters |
| `din-lockup.svg`, `din-lockup-on-dark.svg` | Icon and wordmark together: README headers, the website |
| `din-banner.png`, `din-banner-dark.png` | 1280 × 640: GitHub social preview, website and announcement posts |

Din's icon is from Taara's Night set: a thick calendar pad, tilted −8°, on a deep rust tile, with the Taara star on today. Its colours are one hue and its ramp: tile `#421e0e`, cast shadow `#210f07`, rings `#632c14`, page header and star `#a54a22`, paper `#e8d2c8`, its edges and dots `#d2a490`. Development builds add construction stripes. The banners still show the earlier purple icon until they are redrawn. These are for the icon, banners and website.

### Inside the app

Din wears the Taara UI kit: its colours (a night accent, `#241f31` on light and `#deddda` on dark), its font (Lexend, bundled) and its round controls. It therefore doesn't follow the system's accent colour or interface font. It does follow the system's light or dark style, high contrast, text size, reduced animation, and, unless the person chooses otherwise in Preferences, the 12 or 24-hour clock and first day of the week. Each calendar uses its own colour, shown as a bar, dot or check, never as an event's whole background.

- `src/din/taara.css` and `taara-dark.css` are the kit's files, kept as generated. `style.css` is Din's part, and sets the kit's type sizes in points so that they follow the system's text size. `style-hc.css` is for high contrast.
- The custom-drawn views read their colours and fonts from the same CSS (the `.draw-*` classes; `Theme` in `widgets/draw.py`). No colour is written in Python.

Flathub and GNOME Software banner colours (in the metainfo file):

```xml
<branding>
  <color type="primary" scheme_preference="light">#f8e8e0</color>
  <color type="primary" scheme_preference="dark">#421e0e</color>
</branding>
```

## Which component goes where

Din uses the shared components plus eight of its own (the Din group).

| Part of the app | Component |
| --- | --- |
| Window, sidebar and views | AppWindow, DinLayout |
| Small month and calendars | CalendarList |
| Month, Week and Agenda switch | ToggleGroup (round) |
| Month view | CalendarView |
| Week view | WeekView |
| Agenda view | AgendaView |
| Clicking an event | EventPopover |
| Quick Add | A popover on New Event (`widgets/quickadd.py`): an entry (`widgets/quickentry.py`), what it will add, Edit Details… and Add. Each phrase Din understood gets a dotted underline; the date, time, repeat and place also a soft highlight. `din --quick-add` shows the same form in a small window of its own (`widgets/quickwindow.py`), with an Event/Task toggle |
| New and edit event | FormDialog, with DateTimePicker and RepeatEditor |
| Reminders | Reminder |
| Search events | Search |
| Right-click on events and calendars | ContextMenu |
| Moving, deleting with Undo | Toast |
| Deleting a calendar, editing a repeating event | AlertDialog |
| Preferences | A sidebar of pages with search (`widgets/preferences.py`), since a view switcher has no room for six pages |
| Calendars, import and subscriptions | The Calendars page of Preferences, with CalendarSources |
| Nothing coming up | StatusPage (compact): "No Upcoming Events" |
| Subscription can't be reached | Banner |
| Importing a large file | Progress |
| Dropping an .ics file | DropTarget: "Drop to Add Events" |
| Shortcuts list | ShortcutsDialog (`widgets/shortcuts.py`) |
| About | AboutDialog, developer "Taara" |

## Keyboard shortcuts

The shared shortcuts in Layout and Components apply. Din adds:

| Shortcut | Action |
| --- | --- |
| Ctrl+N | New Event |
| T | Go to today |
| Ctrl+1, Ctrl+2, Ctrl+3 | Month, Week, Agenda |
| Page Up, Page Down (or Alt+Left, Alt+Right) | Previous or next month, week or page |
| Arrow keys | Move the selected day; when events are selected, move them (Ctrl+Up and Down change their end) |
| Enter | Open the selected event, or create one on the selected day |
| Delete | Move the selected event to trash, with Undo |
| F9 | Show or hide the sidebar |
| F1 | Help: the guide on Din's website |

## How data is stored

- Each local calendar is one `.ics` file in Din's data folder. Events are standard iCalendar, repeats are RRULEs, times keep their time zone.
- Din rewrites only the calendar file that changed, keeps unknown properties from other apps untouched, and keeps a backup of each file's previous version.
- Subscriptions are cached locally and refreshed daily; Din only uses the network for what the person adds, turns on or asks for (Check for Updates asks github.com for the newest version, after saying so, and downloads it when Download and Install is pressed).
- Online accounts (Google, Nextcloud, CalDAV) are a later version, with Din's own sign-in, because Din also runs on desktops without GNOME Online Accounts. Passwords and tokens are kept in the system keyring, never in a file.

## Reminders

- Sent with `GNotification` (see Reminder), so they go through the notification portal.
- GNOME shows the reminders of the calendars Din shares with it, so Din quits with its window. On other desktops (or for what GNOME can’t show, such as when to leave) Din turns into a small helper without a window, which sleeps until the next reminder. In a Flatpak it asks for that, and to start at login, through the Background portal.
- Snooze 10 Minutes and Open are the only buttons.

## GNOME guidelines checklist

Check every Din release against this before it ships:

- Built only from libadwaita and GTK widgets as the component cards name; custom drawing only in the calendar views, the small month and Quick Add's marks, using colours from the CSS.
- Works from 360 × 294 up, using the DinLayout breakpoints.
- First day of the week, date formats and 12 or 24-hour time follow the system's settings, unless chosen in Preferences.
- Time zones: events show in the system time zone and keep their own zone in the file.
- Every action reachable by keyboard; every shortcut listed in the ShortcutsDialog; every icon-only button has a tooltip.
- Every event in the month and week grids has an accessible name with title, day, time and calendar.
- Calendar colours are never the only signal: names, checkboxes and text carry the meaning too.
- Text meets 4.5:1 contrast in light and dark.
- Autosaves; no Save button. Undo instead of confirmations, except removing a calendar and choosing which repeats to change.
- Header capitalisation for titles, buttons and menu items; sentence case for descriptions, toasts and notifications.
- Files through portals; the Flatpak needs no home folder access.
- Provides a GNOME Shell search provider for events.
- Remembers window size, the last view and the sidebar state.
