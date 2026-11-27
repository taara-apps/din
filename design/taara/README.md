# Taara

Small, focused apps for the GNOME desktop.

Taara (तारा) is Hindi for "star". Each app in the family is one star: small on its own, part of something bigger when you see them together. The brand is quiet on purpose. Inside the apps, GNOME's own design language does the talking; Taara shows up in the app icons, the developer name, the website and the README banners.

*Taara is a working name. Before you register anything, check that the name is free on GitHub, Flathub and as a domain.*

## Principles

**GNOME first.** Every app follows the GNOME Human Interface Guidelines and uses libadwaita as it comes. The brand never overrides the user's accent colour, fonts or dark style preference.

**One job per app.** An app does one thing completely. If a feature needs a paragraph to explain, it probably belongs in another app.

**Yours, on your machine.** Data stays local by default. Nothing is sent anywhere unless the person connects an account themselves.

**Warm, not loud.** Night and gold, generous space, round shapes. Never gradients, glows or sparkles.

**Same places, every app.** Every app uses the same libadwaita widgets in the same spots, so learning one Taara app teaches you all of them. The Layout and Components section and the component cards say which widget does each job and where it goes.

## Logo

The mark is a gold star rising from the corner of a night tile, with a small ember star above it. It is built from two circles and the tile's 28px corner radius, so it stays clear down to 16px.

| Asset | Use |
| --- | --- |
| `taara-lockup.svg` | Default. Website header, README banners, social cards. |
| `taara-mark.svg` | Favicon, avatar for the GitHub organisation, square spaces. |
| `taara-wordmark.svg` | Where the mark already appears nearby. Night ink on light grounds. |
| `taara-wordmark-on-dark.svg` | White wordmark for night or sky grounds. |
| `taara-mark-mono.svg` | One-colour printing, stickers, embossing. Single ink: night. |

Keep clear space around the lockup equal to the diameter of the small star in the mark (about a sixth of its height). Minimum sizes: mark 16px, lockup 96px wide.

Don't recolour the star, rotate the mark, add a shadow or gradient, put the full-colour mark on a busy photo, or set the word "taara" in a font. The wordmark is drawn from strokes and circles that echo the mark; always use the file.

## Colour

The identity is three colours: **night** `#241f31`, **star** `#f6d32d` and **ember** (`#c64600` on light, `#ffa348` on dark). All three come from the GNOME HIG palette (Dark 4, Yellow 3, Orange 5 and 2), so app icons drawn with that palette sit naturally next to the brand.

Star is a fill colour, not a text colour. It only goes on night or sky. Text on star is always night.

Everything else is a semantic role (`bg-window`, `bg-view`, `label`, `label-secondary`, `separator`, `accent-bg` and so on) that mirrors Adwaita's light and dark styles, and each component has its own tokens on top. See the Tokens section for the three layers.

### Inside a libadwaita app

Don't hardcode these hex values in an app. Use libadwaita's named colours and CSS variables (`var(--accent-bg-color)`, `var(--window-bg-color)` and friends) so the app follows the user's accent and dark style. The only brand colours that reach the app are in its AppStream metadata, which GNOME Software and Flathub use for the app's banner:

```xml
<branding>
  <color type="primary" scheme_preference="light">#fcf3cf</color>
  <color type="primary" scheme_preference="dark">#241f31</color>
</branding>
```

## Type

The type family is **Adwaita Sans**, GNOME's interface font since GNOME 48, which is based on Inter. On the website, load Inter as the fallback so pages match the desktop. Code uses **Adwaita Mono** (based on Iosevka) with JetBrains Mono as the web fallback.

The Interface styles mirror libadwaita's style classes (`.title-1` to `.title-4`, `.heading`, `.body`, `.caption-heading`, `.caption`). In apps, apply the style class, not a size. `display` is for the website hero and banners only.

## Spacing and shape

Spacing runs on GNOME's 6px rhythm: `space-1` 6px through `space-8` 48px. `space-2` (12px) is the default widget margin.

Radii follow libadwaita: `radius-button` 6px for buttons and entries, `radius-card` 12px for cards, boxed lists and popovers, `radius-dialog` 18px for dialogs and sheets. Circles (`radius-pill`) are the brand's signature shape; squares with sharp corners are not used. Every component has its own size, radius and spacing tokens; see each component card.

## App icons

Every app icon follows the GNOME HIG app icon style: a 128px canvas, a three-quarter view with an 8px base for thickness, and colours from the GNOME palette. Draw them in Inkscape and check them in the App Icon Preview app.

The family trait is the rising star: a quarter of a gold (`star`) circle in the lower-left corner of the icon body, as in `app-icon-template.svg`. It is the only brand element allowed on an app icon. The app's own symbol takes the centre. Symbolic (monochrome) icons have no brand trait.

## Naming and IDs

Give each app a short, distinctive name of its own, one or two syllables and easy to say, plus a plain summary that says what it does ("Raag: Play your music"). Plain nouns like "Music" or "Notes" clash with GNOME's own apps, and "Taara Notes" style names repeat the brand on every app. Hindi and Sanskrit words that are easy to say in English fit the family. The family name lives in the developer field:

```xml
<developer id="io.github.taara_apps">
  <name>Taara</name>
</developer>
```

App IDs use reverse DNS. Without a domain, use a GitHub organisation: `io.github.taara_apps.Raag`. Flathub turns a hyphen in the organisation name (`taara-apps`) into an underscore in the ID.

## Apps

| App | Summary | Icon | Status |
| --- | --- | --- | --- |
| Raag | Play your music | `raag-icon.svg` | First app, in development |
| Yaad | Keep your photos close | `yaad-icon.svg` | Planned |
| Din | Plan your days | `din-icon.svg` | Planned |
| Panna | Write, sketch and plan in one place | `panna-icon.svg` | Planned |

**Raag** (राग) is the melodic framework of Indian classical music. Its icon is two beamed notes whose heads are a star and an ember star, on a Dark 3 body with the rising star in the corner.

**Yaad** (याद) means memory in Hindi and Urdu. Its icon is two stacked photos of a night landscape where the star is the moon, on a Blue 3 body with the rising star in the corner. App ID: `io.github.taara_apps.Yaad`.

**Din** (दिन) means day in Hindi and Urdu. Its icon is a month page whose days are small grey stars, with today marked as a gold star on a night disc, on a Purple 3 body with the rising star in the corner. App ID: `io.github.taara_apps.Din`.

**Panna** (पन्ना) means page in Hindi and Urdu. Its icon is a page holding a heading, text lines, a small table and an ember hand-drawn mark, on a Green 5 body with the rising star in the corner. App ID: `io.github.taara_apps.Panna`.

## Voice

Write like a calm, helpful neighbour: short sentences, plain words, no exclamation marks, no jargon a non-developer wouldn't know.

Follow the HIG's capitalisation: header capitalisation for window titles, buttons and menu items ("Open File"); sentence case for labels, descriptions and toasts ("Note moved to trash"). End a button or menu label with an ellipsis only when it opens a dialog that needs more input ("Export…").

Good: "Your notes stay on this computer." Avoid: "Supercharge your productivity with AI-powered notes!"
