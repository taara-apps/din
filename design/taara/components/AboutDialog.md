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
- Donate to Taara is a row on this dialog's main page, under Report an Issue, opening `https://ko-fi.com/taaraapps` in the browser (the app makes no request itself). It is not in the primary menu. libadwaita has no API for rows on that page, so the app adds the row to the list that holds Report an Issue; if it can't find that list (libadwaita changed), it falls back to `add_link()`, which shows the link on the Details page. The AppStream file also has `<url type="donation">`, so Flathub and GNOME Software show a Donate button on the app's page.
- Release notes come from AppStream, so the About window and Flathub always match.
- No logos or brand art inside the dialog beyond the app icon. The developer line is the brand.

## The consumer provides

The AppStream file; the dialog reads everything else from it.

## Tokens

`dialog-bg` · `radius-dialog` · `about-icon-size` · `link` · `card-bg`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
