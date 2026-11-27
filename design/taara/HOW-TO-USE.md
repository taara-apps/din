# Using this folder in a Taara app repo

1. Copy this folder into the repo as `design/taara/`.
2. Add this to the repo's contributor notes, such as `CONTRIBUTING.md` (create it at the repo root if missing):

       ## Design
       This is a Taara app. Before any UI, icon, naming or copy work, read
       `design/taara/README.md`, `design/taara/Layout.md` and the
       matching file in `design/taara/components/`, and follow them. Use libadwaita widgets, style
       classes and named colours; never hardcode the hex values from
       `design/taara/tokens.json` in the app. Logos and icons are in
       `design/taara/logos` and `design/taara/icons`.

3. For Raag, install the icon where GNOME looks for it:
   `data/icons/hicolor/scalable/apps/io.github.taara_apps.Raag.svg`
   (copy of `icons/raag-icon.svg`, renamed to the app ID).

For Yaad, do the same with `icons/yaad-icon.svg` → `data/icons/hicolor/scalable/apps/io.github.taara_apps.Yaad.svg`.

For Din, the same with `icons/din-icon.svg` → `data/icons/hicolor/scalable/apps/io.github.taara_apps.Din.svg`.

For Panna, the same with `icons/panna-icon.svg` → `data/icons/hicolor/scalable/apps/io.github.taara_apps.Panna.svg`.

`tokens.css` is for the website and README pages only.
