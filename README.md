<p align="center">
  <img src="src/din/data/icon.svg" width="128" height="128" alt="">
</p>

# Din

**Plan your days.** Din is a calendar for GNOME, part of [Taara](design/taara/README.md), a family of small apps that each do one job. It's written in Python with GTK 4 and libadwaita, and follows the GNOME Human Interface Guidelines and the Taara layout: adaptive layout, header bar, Adwaita dialogs, toasts with Undo, light and dark styles.

Din keeps the calendars on your computer as plain iCalendar (`.ics`) files in its own folder, written safely and with a backup of each file's previous version, so they work with every other calendar app and sync tool. It also shows them in GNOME Calendar and the top-bar clock, and GNOME reminds you of their events even while Din is closed. Accounts added in **Settings → Online Accounts** show up too: Google, Microsoft 365, Exchange, Nextcloud, and iCloud or any CalDAV server (via "Calendar, Contacts and Files"), through GNOME's calendar service (Evolution Data Server).

The first time it starts, a welcome page asks which calendars to bring over from the other apps on your computer, or to start fresh. Nothing is copied until you choose, and nothing is deleted. **Bring Calendars Over…**, in **Preferences → Accounts**, does it later.

It stays quick with big calendars: years of history, many repeating events, thousands of events (see [Large calendars](#large-calendars)).

<p align="center">
  <a href="https://taara-apps.github.io/assets/video/din-film-hq.mp4"><img src="docs/images/film.webp" width="880" alt="Scenes from Din's film: typing an event in plain words, dragging it, copying events, a café that will be closed, and free times to paste. Click to watch it with sound."></a>
</p>

<p align="center">
  <a href="https://taara-apps.github.io/assets/video/din-film-hq.mp4">▶ Watch the film, with sound</a> (82 seconds) · <a href="https://taara-apps.github.io/#/din">See Din's page</a>
</p>

## Install

Download the file for your system from the [latest release](https://github.com/taara-apps/din/releases/latest), or see [Din's website](https://taara-apps.github.io/din/download.html) for more help:

| You have | Get | Then, in your Downloads folder |
| --- | --- | --- |
| Fedora 43 or later | `taara-din-2.2.0-x86_64.rpm` | `sudo dnf install ./taara-din-2.2.0-x86_64.rpm` |
| Ubuntu 26.04, Debian 13, or later | `taara-din-2.2.0-x86_64.deb` | `sudo apt install ./taara-din-2.2.0-x86_64.deb` |
| Any other Linux, or an older one | `din-2.2.0.flatpak` | `flatpak install --user ./din-2.2.0.flatpak` |
| Nothing you want to install to | `din-2.2.0-x86_64.AppImage` | `chmod +x din-2.2.0-x86_64.AppImage`, then open it |

The RPM and the deb bring everything they need (on KDE, calendars from a link also need `evolution-data-server`, which lets GNOME Keyring take over from KDE Wallet). Two things may be missing for the others:

- **Flatpak:** Ubuntu and Debian don't come with it. Run `sudo apt install flatpak` first (on Arch, `sudo pacman -S flatpak`), and restart the computer once Din is installed, so it shows among your apps.
- **AppImage:** it needs FUSE, which nearly every desktop has. If nothing opens, install `fuse3` with `apt`, `dnf` or `pacman`.

The RPM and the deb are called `taara-din`, and so is their command, because Debian and Ubuntu have another package called `din`. If you have the 2.0 deb, remove it first with `sudo apt remove din`, or an update of the system may replace it with that other program. Your calendars stay.

To build the Flatpak yourself, install the builder and the GNOME SDK once, then run the build script. It installs Din for you and makes `din-2.2.0.flatpak` to share:

```sh
flatpak install --user flathub org.flatpak.Builder org.gnome.Sdk//51
tools/build-flatpak.sh
```

To build a package of each kind, without installing anything, run these. They need `podman`, and put everything in `dist/`:

```sh
tools/build-packages.sh   # an RPM, a deb, an AppImage (with its .zsync file) and a Flatpak
tools/test-packages.sh    # installs and uses each on clean systems, in containers
```

On Arch, make a package from this checkout and install it (`makepkg` needs `sudo pacman -S --needed base-devel`). It asks `pacman` for what Din needs, and pacman removes it again with `sudo pacman -R taara-din`:

```sh
cd build-aux/packages/arch
makepkg -si
```

To update, get the newest Din (`git pull`) and run `makepkg -sif` again: **Check for Updates** tells you about a new version there, but doesn't install it.

The RPM is for Fedora 43 and later, the deb for Ubuntu 26.04, Debian 13 and later, on 64-bit Intel and AMD computers. `build-aux/packages/DEPENDENCIES.md` lists what Din needs and where each package gets it.

With the RPM, the deb and the Arch package, searching from the Activities overview works without further setup. With the Flatpak, turn on Din in GNOME's **Settings → Search** first. The AppImage can't do this. Distributions can package Din with its Meson build (`meson setup build && meson install -C build`).

## Setup

Din uses the system's GTK bindings, so the virtual environment must see system packages:

```sh
sudo dnf install python3-gobject gtk4 libadwaita evolution-data-server blueprint-compiler
uv venv --python /usr/bin/python3 --system-site-packages .venv
uv sync
```

## Run

```sh
uv run din              # or: .venv/bin/python -m din
uv run din --background # only look for reminders, without a window (used at login)
```

To try another language: `LANGUAGE=fr uv run din`.

The UI follows the GNOME Human Interface Guidelines and the Taara brand book in `design/taara/`; the rules the project holds itself to are in `CONTRIBUTING.md`.

On first run Din registers itself with the desktop: `~/.local/share/applications/io.github.taara_apps.Din.desktop` and a matching icon. That puts Din in the app grid, and GNOME Shell needs it to display notifications.

Preferences are stored in GSettings (schema `io.github.taara_apps.Din`), so desktop backups include them and you can read or change them with `gsettings` or dconf Editor. Run from the source folder, point `gsettings` at the compiled schema: `gsettings --schemadir src/din/data list-recursively io.github.taara_apps.Din`. Calendars on this computer are `.ics` files in Din's data folder (`~/.var/app/io.github.taara_apps.Din/data/din/calendars/` in the Flatpak, `~/.local/share/din/calendars/` from source), with each file's previous version in `backups/`; online accounts and subscriptions live in the calendar service.

## Calendars

- **Preferences → Calendars** (`Ctrl+,`) lists every calendar with where it lives and how many events it holds. Each opens its own page to rename it, change its color, show or hide it, export it or remove it (removing asks first, offers to export, and keeps the file in `backups/removed/`). The page also has **New Calendar…**, **Import From File…**, **Export Events…**, **Subscribe to Calendar…** (a webcal/https `.ics` link, refreshed daily) and **Add Public Holidays…**.
- **Preferences → Accounts → Add Account…** connects Din to iCloud, Nextcloud or any other CalDAV server (Fastmail, mailbox.org, your own) by itself, on any desktop. Choose which calendars and task lists to use. They work offline: changes show at once and are sent when there’s a connection. If an event was changed in two places, the server’s version stays and yours goes to **Recently Deleted**. Passwords are kept in your computer’s password store, never in Din’s files, and are only sent to that server, over https. Google, Microsoft 365 and Exchange accounts are added in GNOME Settings → Online Accounts and show in Din too.
- **The sidebar:** right-click a calendar (or press the Menu key) for **Edit Calendar…**, **Export…** and **Remove Calendar**; **New Calendar…** is at the bottom of the list.
- **Opening calendar files:** double-click an `.ics` file in Files, open an invitation attached to an email, or drop files on Din's window (it shows “Drop to Add Events”). A single event asks “Add “Quarterly review”?” with its date, and which calendar it goes in. Several files are added one after another.
- **Refresh** (`Ctrl+R`, main menu) asks online calendars to sync now.
- **Import From File… / Export Events…** read and write standard `.ics` files. Exporting "All calendars" is a full backup, and importing it restores it. Importing a file again updates the events it added before instead of adding them twice, and the toast's **Undo** takes an import back, bringing back anything it replaced. Big imports show their progress, with **Stop**.
- Events use their calendar's color unless you pick one for an event.
- **Add Public Holidays…** adds the holidays of about 250 countries, or of one region, in your language where it’s known. They’re worked out on your computer, for last year to five years ahead. Religious holidays that belong to no country come from Google’s public feeds.
- Birthdays & Anniversaries (from your contacts), holidays and subscribed calendars are read-only.

## Activities search

Din can show events when you search in the GNOME Activities overview. The RPM and the deb set this up by themselves; with the Flatpak, turn on Din in GNOME's **Settings → Search**. Run from the source folder, GNOME Shell only reads search providers from system folders, so this needs one command with administrator rights:

```sh
tools/install-search-provider.sh   # then log out and back in
```

## Using it

Views: **Day**, **Week** (or 3–4 days), **Month** and **Agenda**, switched with the round buttons at the top of the window (`Ctrl+1`, `Ctrl+2`, `Ctrl+3`, `Ctrl+5`). A **Year** view (`Ctrl+4`) can be turned on in Preferences. The period you're looking at is shown under them, with previous and next buttons.

| Action | How |
|---|---|
| New event | `Ctrl+N` or the + button, then type it: “Lunch with Sam tomorrow 1pm at Café Luna” (quick add; **Edit Details…** opens the full editor). Or double-click a day or time slot, or drag across time slots |
| See an event | Click it: a popover shows its time, how it repeats, place, reminders, calendar and notes, with a trash button and **Edit…** |
| Edit | **Edit…** in the popover, double-click the event, or select it and press `Enter` |
| Move | Drag an event to another time or day (any view); every selected event comes along. `Shift` keeps the day or the time. The arrow keys move the selected events too (`Shift`: an hour at a time) |
| Make all-day / timed | Drag an event between the all-day row and the time grid |
| Resize | Drag the top or bottom edge of an event in Day/Week view, or the end of a selected all-day event; `Alt` moves both ends. Or `Ctrl+↑` / `Ctrl+↓` |
| Duplicate | `Alt`+drag the selected events (the originals stay, faded; press or let go of `Alt` mid-drag to switch between copying and moving, `Esc` stops), or `Ctrl+D` |
| Select several | `Ctrl`+drag a box (from anywhere), or `Ctrl`+click or `Shift`+click events; `Ctrl+A` selects all visible, `Esc` clears |
| Line several up | The bar shown while several are selected: Align Start Times, Make Same Length, Space Evenly |
| Copy / cut / paste | `Ctrl+C` / `Ctrl+X`, click a day or time slot, `Ctrl+V` (several events keep their spacing) |
| Delete | `Delete`; the toast offers Undo, and it stays in [Recently Deleted](#recently-deleted) for 30 days |
| Undo / redo | `Ctrl+Z` / `Ctrl+Shift+Z` (last 50 changes, kept after restarting) |
| Search | `Ctrl+F`, or just start typing |
| Go to a date | `Ctrl+G`; `T` or `Ctrl+T` for today, `Page Up` / `Page Down` (or `Alt+←` / `Alt+→`) for previous / next, or swipe sideways with two fingers on a touchpad |
| Zoom the hours | Pinch, `Ctrl`+scroll, or `Ctrl++` / `Ctrl+−` / `Ctrl+0` in the day and week views; zooming out stops when the whole day fits the window |
| Print | `Ctrl+P` (main menu), see [Printing](#printing) |
| Keyboard only | Arrow keys move between days (and times in Day/Week view), `Space` selects the next event on that day, `Enter` opens it or creates one |
| Show or hide the sidebar | `F9` |
| Refresh online calendars | `Ctrl+R` |
| All shortcuts | `Ctrl+?` |

On a **touchscreen**, tap an event to pick it up: drag it to move it, or its round handles to resize it, and tap it again to open it. Hold another event to add it. A finger anywhere else scrolls up and down, or swipes sideways to the next or previous period. In the Agenda, tap an event to open it and hold it for its menu.

Right-click (or hold an empty place, or press the Menu key) for a context menu, with **Move to Calendar**. Changing, moving or deleting an occurrence of a repeating event asks whether it's for this event, this and the following ones, or all of them. When several events are selected, deleting or cutting affects only the selected occurrences.

The **sidebar** (shown or hidden with the button at the top left, or `F9`) has a small month calendar to jump to any day (week numbers, today in a filled circle, a dot under days with events, and the week you're looking at highlighted), your calendars grouped as On This Computer, each online account, and Other Calendars, each with a check box in its color to show or hide it, **Upcoming** events for the next 14 days, your **Tasks** and **World Clocks**. Upcoming events and tasks show the first three, with **Show More** for the rest. In a narrower window the sidebar slides over the calendar instead of sitting beside it. In a narrow window (a phone, or half a screen) the view buttons move to a bar at the bottom, the week view shows 3 days, and the month view shows a dot per event with the selected day's events listed under the month. It works down to 360 × 294 pixels. Din remembers whether the sidebar was open.

In the month view, a day with more events than fit ends with "+N more", which lists them all. In the year view (if turned on), each day with events has a dot under it for each calendar they're in (up to three).

The event editor supports:
- **Repeat rules,** on their own page, with a plain sentence saying what will happen (“Every 2 months on the second Tuesday, 6 times”): every N days, weeks, months or years; specific weekdays; monthly on a day number, "the second Tuesday" or "the last Friday"; ending never, on a date, or after N times. Rules made in other apps that Din can't edit are kept as they are.
- **Time zones:** each event keeps its own zone, and daylight saving is handled. An event in another zone than yours shows a Time Zone row with the time in that zone plus "Your time". To see your whole calendar in another zone (working with a team abroad, or keeping home time while travelling), pick it under **Preferences → Views and Time → Time Zone**.
- **Several reminders per event.**
- **Overlap warning** when the event clashes with another one.
- **Location** with address suggestions as you type, **Show on map** (GNOME Maps, or OpenStreetMap in the browser), the **forecast** there when the event starts, and for shops, cafés and the like, their **opening hours**, with a warning when they're closed or close before the event ends (see [Weather and places](#weather-and-places)).
- **Links and files** attached to the event.
- **Guests:** invitations show who's invited and their answers (going, maybe, not going, no reply yet). When someone else invited you, **Going?** answers Yes, Maybe or No; your calendar's account (Google, Nextcloud, iCloud…) tells the organizer. In your own events in an online account, **Add Guest…** invites people by email; local calendars can't send invitations. **Find a Time** shows when you and your guests are free, within your working hours: Din asks your calendar's account, once you open it, and says whose times it couldn't find out. Invitations you declined look faded in the views; ones you may go to, and events shown as Tentative, have a dashed outline.
- **Video meetings:** a Google Meet, Zoom, Microsoft Teams, Jitsi, Webex, Whereby or GoTo link in the location, link or notes gives the event a **Join** button, in the editor, in the reminder notification and in its right-click menu.
- **Show as busy** and **Private:** free events (a reminder, a holiday) don't block your time for others, or in the overlap warning; private ones show others only the time.
- **Travel time:** a preset or any number of minutes (**Custom…**), shown as a block before the event in the day and week views, with a “Time to Leave” notification. Stored the way Apple Calendar does, so it syncs with iPhones and Macs.

As you type, each phrase Din understood is underlined with dots, and the date, time, repeat and place are highlighted too; what will be added shows below.

**Quick add from any app:** `taara-din --quick-add` (in the Flatpak, `flatpak run io.github.taara_apps.Din --quick-add`) opens a small window to add an event or a task, and closes when it's added; Shift+Enter keeps it open for the next one. Make a shortcut for that command in your system's keyboard settings. **Preferences → Advanced** has the command to copy.

Quick add understands English phrasing: dates (today, tomorrow, friday, next friday, sep 30, 9/30, the 1st, in 3 days; with a weekday too, as in “friday 2 october”, the date counts and the preview says so if the two don't match), several days (oct 3-7, this weekend), times (1pm, 13:00, noon, half past seven, 1-2pm, from 9 to 11am, at 8 in the evening, in 20 minutes), lengths (for 2 hours), “all day”, repeats (every day, every monday and thursday, weekdays, every other week) that can end (until june, for 10 days, 6 times) places (@ Room 4, or “at” followed by a name) and a reminder (remind me 10 min before). It forgives small mistakes: “dentist wendsday 330pm”, “gym mon/wed/fri 7am” and “lunch tomorrow 12-1” work too. The preview under the text shows what it understood.

## Printing

`Ctrl+P` opens a preview of the page as it will print. Choose what to show (a calendar, an agenda, or both), where the calendar goes next to the agenda (left, right, above or below), the period (a day, a week or a month; it starts as the view you're in), portrait or landscape, checkboxes to tick off in the agenda, and event colors. The calendar part is a timeline for a day, a planner for a week, and a grid for a month. A long agenda carries on over more pages. **Print…** opens the system print dialog, where you can also print to a PDF file. **Save as Image…** saves a PNG instead, as tall as its content needs.

## Bottom bar

The bar at the bottom of the window works like a dock: in **Preferences → Bottom Bar** (or its ⋮ menu, **Customize Bottom Bar…**), choose what it shows, and drag the items by their handles to change the order (or press `Alt+↑` / `Alt+↓` on one). It can hold a button per calendar to show or hide it, the next event, how many tasks are due today, the weather now, your world clocks, and New Event, Today, Search, Go to Date and Print buttons. When it's full, it scrolls sideways. On short windows (under 480 pixels high) it hides to leave room for the calendar.

## Weather and places

With a place set under **Preferences → Online Extras**, the forecast for about the next two weeks shows under each date in the day, week and month views, with the day's high and low (just the high where there's no room), and the weather now, if the bottom bar has it. Temperatures are in °C or °F depending on your region, or as you choose there.

Events with a location get the forecast for when they start. When the location is a business (a café, a shop, a pharmacy…), the event editor says what it found ("Café · 12 Main Street, Montreal") and whether it's open then; if it's closed, or closes before the event ends, a warning sign shows on the event in the day, week and month views, with the reason in the Agenda view (and inside the event, in the day and week views, when there's room). A location typed by hand is matched to the nearest business with that name: near your weather place, or else your time zone's city. Pick a suggestion while typing to be sure it's the right one. Not every place lists its opening hours on OpenStreetMap. Locations such as “Office”, “Zoom” or “Online”, web links and phone numbers are never looked up, and answers are remembered for a few days (in `~/.cache/din/places.json`) so the same place isn't looked up again.

These need the internet: address suggestions and opening hours come from OpenStreetMap (Photon and Nominatim), forecasts from Open-Meteo. The locations you type are sent to them. Turn off **Look up places and weather online** to keep everything on your computer. A place picked from the suggestions is saved with the event (as the standard iCalendar `GEO` property), so the lookup doesn't have to guess. Places © OpenStreetMap contributors; weather data by Open-Meteo.com.

## Recently Deleted

Events and tasks you delete or cut stay in **Recently Deleted…**, in the main menu, for 30 days. **Restore** puts one back where it was:

- One occurrence of a repeating event goes back into its series, and keeps what you changed in the series since. If the series is gone or no longer has a place for it, it comes back as an event of its own.
- "This and following" comes back as a repeating event of its own.
- If the calendar was removed, it goes to your default calendar.

Restoring can be undone. **Delete All for Good…** empties the list, and undo can't bring those back either. The list is a file on your computer, `recently-deleted.json` in Din's data folder. Removing a whole calendar isn't part of this: its file is kept in `backups/removed`.

## Countdowns

Turn on **Count Down** in any event to see the days left in the sidebar and in **Countdowns**.

## Templates

**Templates…**, in the main menu, keeps events you add often, with their length, calendar, place, notes and reminders. Pick one, or type its name in quick add: “gym session friday 6pm”. Quick add also offers events you've used before. **Save as Template…** in an event makes one from it.

## Free times

**Copy My Free Times…**, in the main menu, writes down when you're free on the next days, between the times you choose and in any time zone, for you to paste in a message. Nothing is shared or sent.

## Tasks

The sidebar lists your tasks with a check box each, from the same task lists GNOME’s task apps and Nextcloud or Google Tasks use. Type in **New task** and press `Enter` to add one; it understands due dates too (“Buy milk tomorrow”, “Call Sam 5pm”), and shows what it understood, and which list it goes in, as you type. `Esc`, or clicking anywhere else, leaves the field and forgets the text. The **⋮** button beside it opens the full task form, filled in from what you typed, to pick the list, add notes or set the due date exactly. Click a task to change its due date, list or notes. **Drag a task onto the hours** of the day or week view to set time aside for it: an event with its name, while the task stays (or press **Set Time Aside…** in the task). Drag it to another day, in the month view or among the all-day events, to make it due then. Tasks due on a day also appear in the Agenda view next to that day’s events.

A task can have steps to tick off, a priority, a reminder, and repeat: finishing one that repeats sets up the next. **Preferences → Calendars** has your task lists, and **New Task List…** keeps one in Din's own files.

## World clocks

Add cities under **World Clocks** in the sidebar to see their current time and how far ahead or behind they are. Preferences can also show a second time zone next to the hours in the day and week views; in a narrow window its times go under yours, in the same column, to leave room for the days.

## Updates

**Check for Updates…** in the main menu asks github.com for the newest version, after saying so, and tells you what's new. Press **Download and Install** and Din does the rest: it downloads the file for your kind of Din from the release, checks it against the release's checksums, puts it in place and offers to restart. Nothing is downloaded or installed until you press it, and nothing about you or your calendars is sent.

- **RPM and deb:** your system asks for your password, in its own window, because Din is installed for the whole computer. Din never sees the password. If you cancel, nothing changes.
- **AppImage:** no password; the new file takes the old one's place, under the same name. Programs that look after AppImages, such as AppImageUpdate, can update it too: it says where its updates are.
- **Flatpak:** Din shows the steps instead, because a Flatpak can't install anything itself.

Turn on **Check for Updates Automatically** in **Preferences → Online Extras** to have Din look once a day (it's off until you do).

## Accessibility

Everything works from the keyboard (see `Ctrl+?`), including reordering the bottom bar's items (`Alt+↑` / `Alt+↓`). The custom-drawn views describe themselves to screen readers: each day is a list of its events, and moving with the arrow keys announces the day, time or event.

## Translations

All text is translatable (gettext; `po/`). French is included, and still needs a review by a native speaker. To add a language, add its code to `po/LINGUAS` and run `tools/update-translations.sh`, then fill in `po/<code>.po`.

## Data and backups

Din makes a backup of your calendars and task lists every day (**Preferences → Data and Backups**). To go back to one, pick its day and press **Restore**; restoring can be undone. Backups are plain folders of `.ics` files in `backups/daily/`, and files that didn't change take no extra room.

## Preferences

Preferences (`Ctrl+,`) apply right away. The window has a page for each of these, and a search of its own.

- **General:** the system's style, light or dark; a compact mode; the look of the app icon (Night, Glow, Print, Windows or KDE; not in the Flatpak yet, which can't change it); the view Din opens with; and for new events, the calendar they go in, their length, reminders for timed and all-day events, and what dragging snaps to.
- **Views and Time:** first day of the week, whether the week view shows 7, 4 or 3 days, hiding weekends, week numbers, tasks in the calendar (all day, or at the time they’re due), the Year view, and a **second calendar**: Hijri, Hebrew or Chinese dates beside the usual ones, worked out on your computer. Also 12 or 24-hour times (the system's setting unless you choose), the time zone Din shows times in, a second time zone next to the hours, and working hours: different ones for each day, and whether to shade the time outside them in the day and week views.
- **Calendars:** everything under [Calendars](#calendars).
- **Accounts:** adding and removing them, how often they sync (every 15 minutes unless you choose), and whether to sync on mobile data.
- **Notifications:** a switch for each kind (events, time to leave, tasks due with **Mark as Done**, and a morning summary of the day), how long Snooze waits, missed reminders, reminders from a small helper while Din is closed, and starting at login (see below).
- **Bottom Bar:** showing the bar, and what's in it (see [Bottom bar](#bottom-bar)).
- **Online Extras:** looking up places and weather online (off until you turn it on), the weather's place and unit, and checking for updates. **Work Offline** turns all of it off, and pauses syncing Din’s accounts.
- **Data and Backups:** the folder with your calendars, the daily backup, and Recently Deleted.
- **Advanced:** calling the app Calendar instead of Din in its window (see below for the list of apps), the command for quick add from any app, showing Din's calendars in GNOME Calendar and the top bar, and events in the system's search (both on by default).

### Calling it Calendar in the list of apps too

Din can't rename its own launcher: that belongs to the package. A copy with another name, in your own folder, is used instead of it. For the Flatpak:

```sh
app=io.github.taara_apps.Din.desktop
mkdir -p ~/.local/share/applications
sed -E '/^\[Desktop Action/,$!s/^Name(\[[^]]*\])?=.*/Name\1=Calendar/' \
  /var/lib/flatpak/exports/share/applications/$app > ~/.local/share/applications/$app
```

If you installed the Flatpak for yourself only (`--user`), the launcher is in `~/.local/share/flatpak/exports/share/applications/`; from an RPM or deb package, it's in `/usr/share/applications/`. To go back, delete the copy; do that too if you remove Din. GNOME's own calendar app may also be called Calendar.

## Reminders while Din is closed

Reminders are desktop notifications. They include reminders set in other apps (such as Google Calendar on your phone).

- **On GNOME**, the desktop shows them itself, with **Show in GNOME Calendar** on (under Advanced; the default). Nothing of Din has to run: closing the window quits it.
- **On other desktops**, and for what GNOME can't show (such as **Time to Leave**), Din turns into a small helper when you close it. It has no window and sleeps until the next reminder, so it uses no processor time and about a tenth of the app's memory. It ends when you open Din again.

Din's own reminders have **Snooze** and **Open** (or **Join** for a video meeting). Ones that came due while the computer was off are shown on the next start, up to 2 days back. None comes twice.

In Preferences (`Ctrl+,`), under Notifications:
- **Keep Reminding Me**: turn off to have no helper.
- **Start at Login**: adds `~/.config/autostart/io.github.taara_apps.Din.desktop`, so reminders come before you open Din.

## Large calendars

Din is tested with a calendar of about 8,500 events: ten years of history, 150 repeating events with edited and skipped occurrences, 300 yearly birthdays, and invitations with up to 25 guests. `uv run tools/benchmark.py` builds that calendar in a private, throwaway calendar service (inside a headless GNOME compositor, so nothing shows on your screen) and times it on your machine. On a recent laptop: moving to the next day, week or month takes 3–8 ms, the next year about 2 ms (0.4 s for one Din hasn’t worked out yet), drawing a frame 4–11 ms (6–16 ms on a HiDPI screen), a change to an event shows after 36 ms, search results 75 ms after the last letter, loading everything at startup takes 0.3 s and importing it 0.8 s. What makes that work, on slower machines too:

- **Repeating events** are worked out a year at a time and kept until the event changes. For a series that began years ago, Din skips ahead to that year instead of stepping through every occurrence since the first. Each occurrence is converted with as few calls into libical as it takes.
- **Working ahead while idle:** after you move, Din works out repeating events for the years around the one on screen (and, in the Year view, their busy days) in small slices when nothing else is happening, so moving into a new year rarely waits. It never takes more than a few milliseconds at a time, so drawing and typing don't wait for it.
- **The Year view** asks for days with events and their colors, kept per calendar and year until the calendar changes, not for every occurrence. What each repeating event adds to them is kept until that event changes, so changing one repeating event works out only that event again.
- **One-off events** are kept sorted by start time, so finding a week's events doesn't look at all of them. Changing a few events changes only their places in that order, and the days with events are kept unless an event moved to another time or color.
- **Guest lists** are read only when needed (opening an event, an invitation's answer), not for every event at startup.
- **Drawing:** text is laid out once and reused between frames; settings, colors, opening-hours warnings and screen reader descriptions are kept between frames rather than worked out for every event in every frame. The sidebar month reuses its widgets instead of making new ones.
- **The Agenda** only rebuilds the days whose events changed. A long agenda shows its first events at once, builds a few screens between frames, and the rest as you scroll. Search results are built between frames too.
- **Imports** go in 200 events at a time and are written to the file once, and calendar files are read and written in the background.

Threads don't help here: expanding repeating events calls back into Python for every occurrence, so with Python's global lock more threads are slower, not faster (measured: 2 threads 1.3× slower, 12 threads 9×). Din uses the hardware by doing less work, doing it ahead while idle, and leaving compositing to GTK's GPU renderer.

To see where time goes: `DIN_PROFILE=year uv run tools/benchmark.py` profiles moving between periods in a view, and `DIN_PROFILE_DRAW=week …` drawing one of its frames.

## Website

The project's website is in `docs/`, a static site with no build step and nothing loaded from other servers:

- `index.html`: the home page, with the views, a working quick add demo (`quickadd.js`, the same rules as `src/din/model/quickadd.py` in JavaScript), the features, questions and answers;
- `guide.html`: the user guide, with every keyboard shortcut;
- `download.html`: installing, building, troubleshooting and what's new;
- `404.html`: shown by GitHub Pages for missing pages;
- `site.js` and `style.css`, shared by all pages;
- `taara.css` (a copy of `design/taara/tokens.css`), `taara-mark.svg` and `taara-wordmark-on-dark.svg`: Taara's colors, spacing and type, and the logo in the footer. `style.css` takes its colors from `taara.css`, so the site follows the brand and looks like the app.

Screenshots come in light and dark and follow the visitor's style, which they can also pick on the site. `uv run tools/take-screenshots.py` takes them all again (or some: `… week day`), with a sample week in a private, throwaway calendar service, a made-up forecast and settings kept in memory, inside a headless GNOME compositor: nothing shows on your screen, your own calendars and settings never appear, and nothing goes online. It needs `mutter`. `REPO` at the top of `docs/site.js` holds the repository's address, for the download button, the source code links and the clone step.

The site is published at <https://taara-apps.github.io/din/>, from the Taara website's repository ([taara-apps/taara-apps.github.io](https://github.com/taara-apps/taara-apps.github.io)), which keeps a copy of `docs/` in its `din/` folder. After changing the site here, copy `docs/` there and push it. Don't turn on GitHub Pages for this repository: it would take over the same address.

The pages also work opened straight from the folder. To preview them as they'll be served: `python3 -m http.server -d docs`.

## Development

```sh
tools/check.sh                   # every check below, side by side: before a commit, and on GitHub
uv run pytest                    # unit tests: event model, iCalendar conversion, repeat rules,
                                 # invitations, meeting links, quick add, settings, world clocks,
                                 # places, weather, UI files, translations
tests/run-eds-tests.sh           # calendar-service tests: saving, repeating events, import/export,
                                 # reminders, subscriptions and tasks, in a private throwaway session
tests/run-window-tests.sh        # Din's real window, on a hidden desktop (needs mutter)
tools/build-resources.sh         # after editing src/din/ui/*.blp, style.css, icons or the settings schema
tools/update-translations.sh     # after changing any user-visible text
uv run tools/take-screenshots.py # the website's screenshots (see Website)
uv run tools/benchmark.py        # how fast Din is with a big calendar (see Large calendars)
```

The calendar-service tests never touch your own calendars: they run their own D-Bus session with temporary folders. Among the unit tests, `test_ical.py` checks that skipping ahead in long-running series gives exactly the same occurrences as stepping through them, for many kinds of repeat rules, time zones (including daylight saving changes) and all-day events.

## Layout

```
src/din/
  application.py  Adw.Application: actions, preferences, about, shortcuts (wiring)
  window.py       main window: header bar, view toggles, sidebar, event actions, undo (wiring)
  model/          Din's data, with no GTK (tests/test_layout.py checks):
    models.py       Event / Occurrence model
    ical.py         Event <-> iCalendar conversion, time zones, repeat rules
    localstore.py   Din's own calendar files: safe writes, backups, other apps' data kept
    eds.py          the backend: Din's files and Evolution Data Server (online accounts,
                    subscriptions, task lists); live cache, recurrence, saving, import/export
    accounts.py     Din's own accounts: when they sync, and their list
    caldav.py       talking to a calendar server (with the caldav package)
    sync.py         keeping a server's calendar and its copy here the same
    passwords.py    the accounts' passwords, in the computer's password store
    oauth.py        signing in on the service's own page in the browser (Google)
    repeat.py       how an event repeats, in one sentence
    dates.py        date formats that follow the region
    quickadd.py     parses “Lunch with Sam tomorrow 1pm”
    history.py      undo/redo history saved to ~/.local/state/din/history.json
    trash.py        Recently Deleted: what's kept for 30 days, and where
    backups.py      a backup every day, and going back to one
    templates.py    events you add often
    tasks.py        steps, repeating and finishing tasks
    workhours.py    working hours for each day
    otherdates.py   Hijri, Hebrew and Chinese dates
    files.py        Din's data folder and safe file writing
    holidays.py     public holidays, by country and region
    meetings.py     video meeting links (Google Meet, Zoom, Teams…) for the Join button
  widgets/        one module per component:
    canvas.py       pointer and keyboard handling for the drawn views
    month.py, timegrid.py (day, week), year.py, agenda.py
    eventpopover.py what clicking an event shows
    editor.py       the event dialog, with its Repeat page
    calendars.py    the calendar list's dialogs and the Calendars page in Preferences
    accounts.py     adding accounts, and their pages in Preferences
    minicalendar.py the sidebar's month
    quickadd.py     quick add; quickentry.py is its text field, quickwindow.py its own window
    search.py       what a search finds, and the recent searches
    dock.py         the bottom bar and its Preferences page
    deleted.py      Recently Deleted
    findtime.py     Find a Time, the event dialog's page with times that suit the guests
    freetimes.py    Copy My Free Times
    tasks.py        task dialog and task rows
    print_dialog.py the print dialog with its preview
    place_search.py address suggestions under an entry
    preferences.py  the Preferences window; datapage.py and workhours.py are pages of it
    welcome.py      the first start, and Bring Calendars Over
    countdowns.py, templates.py
    ink.py          the chosen toggle, row or week, whose background flows to the next
    motion.py       how pages slide and events glide
    swipe.py        swiping sideways to the next or previous page
    draw.py         drawing helpers; fonts and colors read from libadwaita style classes
    style.py        generated CSS classes for user-chosen calendar/event colors
  printing.py     printouts: calendar and agenda layouts, pages, PDF and image output
  places.py       address search, opening hours (OpenStreetMap)
  weather.py      forecasts (Open-Meteo)
  online.py       small background web requests (only when turned on)
  worldclock.py   world clock helpers
  search_provider.py  GNOME Shell search provider (D-Bus)
  reminders.py    which reminders are due, and which the desktop shows itself
  waiting.py      the small helper that reminds while Din is closed (no GTK)
  handover.py     `din --quick-add` while Din is open: asks the open one (no GTK)
  frozen.py       the question when the open one doesn't answer
  stuck.py        a Din that hangs while it starts ends itself
  notify.py       the notifications, and the list of the coming ones
  desktop.py      .desktop entry, icon, start at login
  memory.py       hands freed memory back to the system once Din is left alone
  config.py       preferences, in GSettings (schema in data/)
  i18n.py         gettext setup (po/ has the translations)
  changes.py      saving changes, undo and redo
  drops.py        dragged events, shown where they were dropped until their calendar has them
  layout.py       overlap/lane layout and drag state (no UI)
  resources.py    loads data/din.gresource (built by tools/build-resources.sh)
  ui/             the UI, in Blueprint: window, event dialog, preferences, task dialog,
                  print dialog, shortcuts dialog
  icons/          custom symbolic icons
  style.css       the few style rules libadwaita doesn't have (compiled into the GResource)
  locale/         compiled translations (built by tools/update-translations.sh)
po/               translations (din.pot template, fr.po)
tests/            unit tests, and calendar-service tests run by run-eds-tests.sh, and
                  the real window's (window/) run by run-window-tests.sh
tools/            check.sh, build-resources.sh, update-translations.sh, install-search-provider.sh,
                  build-flatpak.sh, build-packages.sh, test-packages.sh, take-screenshots.py, benchmark.py
data/             desktop entry, app metadata, settings schema and D-Bus service for installed builds
design/taara/     the Taara brand book: principles, layout, components, logos and icons
build-aux/        the Flatpak manifests (release, and Devel for development builds), and what the RPM,
                  deb and Arch package are made from (packages/)
```

## Google accounts

Din has its own Google sign-in, but shows it only once Din is registered with Google. Until then, add Google in GNOME Settings → Online Accounts. To register it:

1. At [console.cloud.google.com](https://console.cloud.google.com), make a project and turn on the **CalDAV API** and the **Google Calendar API**.
2. Set up the consent screen for external users, with the scopes `openid`, `email` and `https://www.googleapis.com/auth/calendar`.
3. Make an OAuth client of the type **Desktop app**.
4. Try it from source: `DIN_GOOGLE_CLIENT="ID:SECRET" uv run din`. Then put both in `GOOGLE_CLIENT` and `GOOGLE_SECRET` in `src/din/model/oauth.py`. (For desktop apps, Google doesn't treat this secret as one.)

Until Google has verified Din, it warns people when they sign in and allows only 100 of them.

## License

Din is free software: you can use, study, share and change it under the terms of the [GNU General Public License](LICENSE), version 3 or (at your option) any later version. If you distribute Din or a program based on it, you must share its source code under the same license.

© 2026 Nave Kuhar
