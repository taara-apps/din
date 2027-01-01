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

Din's icon is from Taara's Night set: a thick calendar pad, tilted −8°, on a deep rust tile, with the Taara star on today. Its colours are one hue and its ramp: tile `#421e0e`, cast shadow `#210f07`, rings `#632c14`, page header and star `#a54a22`, paper `#e8d2c8`, its edges and dots `#d2a490`. Development builds add construction stripes. The banners still show the earlier purple icon until they are redrawn. These are for the icon, banners and website. Inside the app, Din wears the Taara UI kit, with the kit's accent colour and font, and each calendar uses its own colour.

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
| New and edit event | FormDialog, with DateTimePicker and RepeatEditor |
| Reminders | Reminder |
| Search events | Search |
| Right-click on events and calendars | ContextMenu |
| Moving, deleting with Undo | Toast |
| Deleting a calendar, editing a repeating event | AlertDialog |
| Calendars, import and subscriptions | PreferencesDialog with CalendarSources |
| Nothing coming up | StatusPage (compact): "No Upcoming Events" |
| Subscription can't be reached | Banner |
| Importing a large file | Progress |
| Dropping an .ics file | DropTarget: "Drop to Add Events" |
| Shortcuts list | ShortcutsDialog |
| About | AboutDialog, developer "Taara" |

## Keyboard shortcuts

The shared shortcuts in Layout and Components apply. Din adds:

| Shortcut | Action |
| --- | --- |
| Ctrl+N | New Event |
| T | Go to today |
| Ctrl+1, Ctrl+2, Ctrl+3 | Month, Week, Agenda |
| Page Up, Page Down (or Alt+Left, Alt+Right) | Previous or next month, week or page |
| Arrow keys | Move the selected day, or between events |
| Enter | Open the selected event, or create one on the selected day |
| Delete | Move the selected event to trash, with Undo |
| F9 | Show or hide the sidebar |

## How data is stored

- Each local calendar is one `.ics` file in Din's data folder. Events are standard iCalendar, repeats are RRULEs, times keep their time zone.
- Din rewrites only the calendar file that changed, keeps unknown properties from other apps untouched, and keeps a backup of each file's previous version.
- Subscriptions are cached locally and refreshed daily; Din only uses the network for what the person adds or turns on.
- Online accounts (Google, Nextcloud, CalDAV) are a later version, with Din's own sign-in, because Din also runs on desktops without GNOME Online Accounts. Passwords and tokens are kept in the system keyring, never in a file.

## Reminders

- Sent with `GNotification` (see Reminder), so they go through the notification portal.
- To remind while the window is closed, Din asks to run in the background and start at login through the Background portal, and says why the first time a reminder is set.
- Snooze 10 Minutes and Open are the only buttons.

## GNOME guidelines checklist

Check every Din release against this before it ships:

- Built only from libadwaita and GTK widgets as the component cards name; custom drawing only in the month and week grids, using libadwaita's named colours.
- Works from 360 × 294 up, using the DinLayout breakpoints.
- First day of the week, date formats and 12 or 24-hour time follow the system's settings.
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
