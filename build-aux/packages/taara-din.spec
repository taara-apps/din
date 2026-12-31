# SPDX-FileCopyrightText: 2026 Nave Kuhar
# SPDX-License-Identifier: GPL-3.0-or-later

# tools/build-packages.sh runs this over a folder ("tree") that holds Din as installed, so
# the RPM and the deb have the same files. What each requirement is for: DEPENDENCIES.md.
%global debug_package %{nil}
%global __brp_python_bytecompile %{nil}
%global __provides_exclude_from ^/usr/lib/taara-din/.*$

Name:           taara-din
Version:        %{din_version}
Release:        1
Summary:        Plan your days
License:        GPL-3.0-or-later AND LGPL-3.0-or-later AND MIT AND BSD-2-Clause AND BSD-3-Clause AND Apache-2.0 AND MPL-2.0 AND ISC AND OFL-1.1
URL:            https://taara-apps.github.io/din/
Vendor:         Taara

Requires:       python3 >= 3.13
Requires:       python3-gobject
Requires:       python3-lxml
Requires:       python3-pyyaml
Requires:       gtk4 >= 4.18
Requires:       libadwaita >= 1.7
Requires:       evolution-data-server
Requires:       libical-glib
# The descriptions of GLib and libxml2 that the calendar libraries refer to:
Requires:       gobject-introspection
Requires:       libsoup3
Requires:       libsecret
Requires:       dconf
Requires:       adwaita-icon-theme
Requires:       hicolor-icon-theme
Requires(posttrans): python3
Requires(preun): findutils
# Any desktop's own will do: on KDE, nothing of GNOME comes along.
Recommends:     (xdg-desktop-portal-gtk or xdg-desktop-portal-gnome or xdg-desktop-portal-kde)
Recommends:     (gnome-keyring or kf6-kwallet)
# Check for Updates installs a new version with it.
Recommends:     polkit
# Its name up to 2.0.1. (Debian's din is a synthesizer: hence the new one.)
Obsoletes:      din < 2.1

%description
Din is a calendar for the GNOME desktop. Type an event in plain words, drag it when
plans change, and keep everything in plain files on your computer. It has day, week,
month, year and agenda views, repeating events, reminders and tasks, and works with
online calendars.

%install
cp -a %{din_tree}/. %{buildroot}/

# Python starts faster from compiled files; made here, for the Python that is installed.
# Not the holidays of 250 countries: they'd take 4 MB, and Din opens one or two, in 5 ms more.
%global compile find /usr/share/taara-din /usr/lib/taara-din -name __pycache__ -type d -prune -exec rm -rf {} + ; python3 -m compileall -q -x 'holidays/(countries|calendars)/' /usr/share/taara-din /usr/lib/taara-din >/dev/null 2>&1 || :

# After the older version's files are gone, so nothing of them stays compiled.
%posttrans
%{compile}

%triggerin -- python3
%{compile}

%preun
if [ $1 -eq 0 ]; then
  find /usr/share/taara-din /usr/lib/taara-din -name __pycache__ -type d -prune -exec rm -rf {} + || :
fi

%files -f %{din_files}
