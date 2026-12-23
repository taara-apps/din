# Taara

Small, focused apps for the GNOME desktop.

Taara (तारा) is Hindi for "star". Each app in the family is one star: small on its own, part of something bigger when you see them together. The brand is quiet on purpose. Inside the apps, GNOME's own design language does the talking; Taara shows up in the app icons, the developer name, the website and the README banners.

*Taara is a working name. Before you register anything, check that the name is free on GitHub, Flathub and as a domain.*

## Principles

**GNOME first.** Every app follows the GNOME Human Interface Guidelines and is built from libadwaita's widgets. A Taara app that wears the Taara UI kit (`taara.css`; Din does) brings its own accent colour, font and round controls, and doesn't follow the system's. An app without the kit uses libadwaita as it comes. Either way the app follows the system's light or dark style, high contrast, text size and reduced animation.

**One job per app.** An app does one thing completely. If a feature needs a paragraph to explain, it probably belongs in another app.

**Yours, on your machine.** Data stays local by default. Nothing is sent anywhere unless the person connects an account themselves.

**Warm, not loud.** Night and gold, generous space, round shapes. Never gradients, glows or sparkles.

**Same places, every app.** Every app uses the same libadwaita widgets in the same spots, so learning one Taara app teaches you all of them. The Layout and Components section and the component cards say which widget does each job and where it goes.

## Logo

The mark is a gold star rising from the corner of an ink tile, with a small white star above it. It sits on the same Syahi tile as the app icons and is built from two circles, so it stays clear down to 16px.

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

Don't hardcode these hex values in an app. Use CSS variables (`var(--accent-bg-color)`, `var(--window-bg-color)` and friends), so the app follows the user's dark style and, without the Taara UI kit, their accent colour. The kit sets the same variables to its own values in `taara.css` and `taara-dark.css`; leave those files as generated. Beyond the kit, the only brand colours that reach the app are in its AppStream metadata, which GNOME Software and Flathub use for the app's banner:

```xml
<branding>
  <color type="primary" scheme_preference="light">#fcf3cf</color>
  <color type="primary" scheme_preference="dark">#241f31</color>
</branding>
```

## Type

The type family is **Adwaita Sans**, GNOME's interface font since GNOME 48, which is based on Inter. On the website, load Inter as the fallback so pages match the desktop. Code uses **Adwaita Mono** (based on Iosevka) with JetBrains Mono as the web fallback.

The Interface styles mirror libadwaita's style classes (`.title-1` to `.title-4`, `.heading`, `.body`, `.caption-heading`, `.caption`). Apps with the Taara UI kit use its font, **Lexend**, bundled with the app. In apps, apply the style class, not a size. `display` is for the website hero and banners only.

## Spacing and shape

Spacing runs on GNOME's 6px rhythm: `space-1` 6px through `space-8` 48px. `space-2` (12px) is the default widget margin.

Radii follow libadwaita: `radius-button` 6px for buttons and entries, `radius-card` 12px for cards, boxed lists and popovers, `radius-dialog` 18px for dialogs and sheets. Circles (`radius-pill`) are the brand's signature shape; squares with sharp corners are not used. Every component has its own size, radius and spacing tokens; see each component card.

## App icons

Every app icon follows the Taara icon rules in `icons/RULES.md`. All apps share one tile: a 112px Syahi (ink) squircle on a 128px canvas, from `#2b2638` at the top to `#1c1825` at the bottom. On it sits one abstract mark in warm white `#f6f5f4`. The mark says what the app's name means and quietly shows what the app does.

The family trait is Taara gold: exactly one part of each mark is gold (`#f5c211`). Start from `app-icon-template.svg`. Symbolic icons are 16px, with 1.8px round lines in one colour, and the gold part becomes the filled shape.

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

**Raag** (राग) is the melodic framework of Indian classical music. Its icon is sound bars that fade from loud to quiet. Their outline makes a play button, and the loudest bar is gold.

**Yaad** (याद) means memory in Hindi and Urdu. Its icon is a photo of a hill in a frame, with a gold sun that rises past the frame, the way a memory stays bigger than the picture. App ID: `io.github.taara_apps.Yaad`.

**Din** (दिन) means day in Hindi and Urdu. Its icon is a calendar pad on a deep honey tile, tilted −8°, with the Taara star on today (the Night set, like Raag's newest icon). App ID: `io.github.taara_apps.Din`.

**Panna** (पन्ना) means page in Hindi and Urdu. Its icon is a page with lines of writing, a turned corner and a gold ribbon that keeps your place. App ID: `io.github.taara_apps.Panna`.

## Voice

Write like a calm, helpful neighbour: short sentences, plain words, no exclamation marks, no jargon a non-developer wouldn't know.

Follow the HIG's capitalisation: header capitalisation for window titles, buttons and menu items ("Open File"); sentence case for labels, descriptions and toasts ("Note moved to trash"). End a button or menu label with an ellipsis only when it opens a dialog that needs more input ("Export…").

Good: "Your notes stay on this computer." Avoid: "Supercharge your productivity with AI-powered notes!"
