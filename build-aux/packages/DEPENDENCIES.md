# What Din needs, and who brings it

Everything Din uses while it runs, what goes wrong without it, and where each kind of
install gets it. "Asked for" means the package names it, so `dnf` or `apt` installs it with
Din. `tools/test-packages.sh` installs the packages on clean systems, with nothing
optional, and checks this list by using Din.

| What | For | Without it | Flatpak | RPM (Fedora) | deb (Ubuntu, Debian) |
| --- | --- | --- | --- | --- | --- |
| Python 3.13 | everything | doesn't start | GNOME runtime | `python3` | `python3` |
| PyGObject, pycairo | Python's way to GTK | doesn't start | GNOME runtime | `python3-gobject` | `python3-gi`, `python3-gi-cairo` |
| GTK 4.18, libadwaita 1.7 | the whole app | doesn't start | GNOME runtime | `gtk4`, `libadwaita` | `gir1.2-gtk-4.0`, `gir1.2-adw-1` |
| libecal, libedataserver | reading calendars | doesn't start | in the Flatpak | `evolution-data-server` | `gir1.2-ecal-2.0`, `gir1.2-edataserver-1.2` |
| evolution-data-server | GNOME's calendars and online accounts | no calendars from a link; Din's own calendars and accounts still work | the desktop's | `evolution-data-server` | `evolution-data-server`, except on KDE (see below) |
| libical-glib | reading and writing `.ics` | doesn't start | in the Flatpak | `libical-glib` | `gir1.2-ical-3.0` |
| descriptions of GLib and libxml2 for Python | libecal refers to them | doesn't start | GNOME runtime | `gobject-introspection` | `gir1.2-glib-2.0`, `gir1.2-freedesktop`, brought by the rest |
| libsoup 3 | subscriptions, weather, places | doesn't start | GNOME runtime | `libsoup3` | `gir1.2-soup-3.0` |
| libsecret | passwords of online accounts | can't sign in | GNOME runtime | `libsecret` | `gir1.2-secret-1` |
| lxml, PyYAML | online accounts | can't sync | in the Flatpak | `python3-lxml`, `python3-pyyaml` | `python3-lxml`, `python3-yaml` |
| dconf | keeping settings | settings are forgotten | GNOME runtime | `dconf` | `dconf-gsettings-backend` |
| librsvg's image loader | reading SVG icons, before GTK 4.20 | thicker icons, some missing | not needed | not needed | `librsvg2-common` |
| Adwaita and hicolor icons | icons Taara doesn't draw | blank spots | GNOME runtime | `adwaita-icon-theme`, `hicolor-icon-theme` | the same names |
| caldav, icalendar, requests, holidays, opening-hours-py and the other Python packages of the Flatpak manifest | accounts, holidays, opening hours, other calendars | those parts don't work | in the Flatpak | **in the package** (`/usr/lib/taara-din`) | **in the package** (`/usr/lib/taara-din`) |

The Python packages in `/usr/lib/taara-din` are the very files the Flatpak has, checked against the
same checksums (`vendor.py`), with their licences next to them (or in
`/usr/share/taara-din/licenses`, for one that leaves it out). Only Din sees them. lxml and
PyYAML come from the system because their builds fit a single Python version.

Asked for politely (installed by default; Din copes without them): `polkit` (`pkexec` in the deb),
for the password when Din installs its own update, `ca-certificates` in the deb, to know GitHub,
a desktop portal and
a keyring. The ones a desktop already has are enough.

On KDE, the deb leaves out `evolution-data-server`: Debian's and Ubuntu's asks for GNOME
Keyring, which takes the place of KDE's wallet from the next login on, so other apps no
longer find their passwords.

On Arch, `arch/PKGBUILD` makes a package from the checkout, with the same Python packages in
`/usr/lib/taara-din`. It asks for `python`, `python-gobject`, `python-cairo`, `python-lxml`,
`python-yaml`, `gtk4`, `libadwaita`, `evolution-data-server`, `libical`,
`gobject-introspection-runtime` (the descriptions of libxml2), `libsoup3`, `libsecret`, `dconf`
and the two icon themes. Arch has libical 4, the others libical 3: Din uses the one libecal was
built with (`model/ical.py`). The package has no updater, and `tools/build-packages.sh` and
`tools/test-packages.sh` leave it out.

The AppImage brings all of it: the deb's list from Ubuntu 26.04, with GTK, Python and the C
library (`appimage_libs.py`). It uses the system's C library instead when
that one is newer, so the system's graphics driver loads. From the system it needs FUSE
(`fuse3`; without it, start it with `--appimage-extract-and-run`), a graphics driver with
`libgbm`, fonts and a D-Bus session.
