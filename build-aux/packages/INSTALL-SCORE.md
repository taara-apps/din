# How easy Din is to install

100 points, less what stands in the way of someone who has never installed an app from a
website. Score each release the same way, on real desktops, to see if it gets better.

| Way to install | 2.0.1 | 2.1.0 | What still costs points |
| --- | --- | --- | --- |
| RPM, Fedora (GNOME) | 72 | 72 | choosing a file −5, warnings −4, wrong name or icon −4, no updates −15 |
| RPM, Fedora KDE | 52 | 72 | choosing a file −5, warnings −4, wrong name or icon −4, no updates −15 |
| deb, Ubuntu 26.04 | 43 | 68 | choosing a file −5, warnings ×2 −8, wrong name or icon −4, no updates −15 |
| deb, Kubuntu 26.04 | 23 | 68 | choosing a file −5, warnings ×2 −8, wrong name or icon −4, no updates −15 |
| Flatpak, Fedora | 68 | 68 | choosing a file −5, second password −4, disk space −5, no updates −15, system search −3 |
| Flatpak, Ubuntu or Debian | 29 | 29 | choosing a file −5, terminal −20, Flatpak first −15, restart −8, disk space −5, no updates −15, system search −3 |
| AppImage, any | – | 69 | choosing a file −5, extra steps ×2 −8, no updates −15, system search −3 |

2.1.0 was installed on Ubuntu 24.04 and 26.04, Kubuntu 26.04, Debian 13 with Xfce and Fedora 45
(December 2026). 2.0.1 was installed on Ubuntu 26.04; its other rows follow from what its
packages ask for. What each thing costs is a judgement, not a measurement:

| What stands in the way | Points |
| --- | --- |
| Has to pick the right file for their system | 5 |
| Each step beyond download, open, confirm | 4 |
| Can't be done without the terminal | 20 |
| Something else has to be installed first | 15 |
| Needs a restart or new login before it shows up | 8 |
| Each password after the first | 4 |
| Each 'unsafe' or 'unknown' warning | 4 |
| Shown under another name or icon while installing | 4 |
| Over 500 MB on disk | 5 |
| No updates by themselves | 15 |
| A normal system update can break or replace it | 25 |
| Changes something else on the system | 20 |
| Events aren't in the system's search | 3 |

## What would help most

1. **Flathub.** No file to choose, no warnings, updates by themselves, and it's already set up on
   many systems. Worth 20 points or more for every kind of system.
2. **Din's own package repositories** for `dnf` and `apt`: the RPM and the deb would update with
   the system (15 points), and a signature takes away a warning (4).
3. **Updates for the AppImage** by itself (15 points).
