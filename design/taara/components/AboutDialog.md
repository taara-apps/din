# AboutDialog

The About window, where the Taara name appears inside an app. Widget: `AdwAboutDialog`, ideally built from the app's AppStream file with `adw_about_dialog_new_from_appdata()`.

## Fields

| Field | Value |
| --- | --- |
| Application icon | The app ID, so it shows the Taara app icon |
| Application name | The app's name: "Raag" |
| Developer name | Always "Taara" |
| Version | From AppStream release notes |
| Website | The Taara website page for this app |
| Issue URL | The app's GitHub issues page |
| License | GPL-3.0-or-later unless the project decides otherwise |
| Developers | Naveen and every contributor |

## Rules

- Opened from "About *App Name*" in the primary menu. No About button anywhere else.
- Release notes come from AppStream, so the About window and Flathub always match.
- No logos or brand art inside the dialog beyond the app icon. The developer line is the brand.

## The consumer provides

The AppStream file; the dialog reads everything else from it.
