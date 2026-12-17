# Taara app icon rules

Version 2, 17 December 2026. These rules sit on top of the Taara UI 1.0 kit.
Each rule names the kit rule it comes from where there is one. An app icon is
done only when it passes every rule below.

The Taara soul, in four lines:
- **Calm.** One tile, one mark, one touch of gold.
- **Round.** Pills, circles and soft corners, nested the kit's way.
- **Meaningful.** The mark says what the app's name means, and quietly shows what the app does.
- **Yours.** Small apps that stay on your device. The icon looks like a tool, not an ad.

## 1. Canvas and tile

- The canvas is 128 × 128 px.
- The tile is a squircle (superellipse, n = 5), 112 × 112 px, with an 8 px margin.
- Every app uses the same tile: Syahi ink, a gradient from #2b2638 at the top to #1c1825 at the bottom.
- The tile has a 1 px white edge at 10 %, so it holds on a black desktop (the kit's dark-mode edge).

## 2. One mark

- Each app has one abstract mark, not a drawing of an object.
- The mark comes from the meaning of the app's name.
- The mark also carries one quiet hint of what the app does. A user should be able to guess
  the app from the icon alone, but the hint is never a literal picture.
- Keep the mark inside the centre 84 × 84 px (22 to 106). No text, letters or numbers.

## 3. Three colours only

| Role | Colour | Use |
| --- | --- | --- |
| Mark | #f6f5f4 warm white | The main shapes |
| Quiet | #f6f5f4 at 28 % | Guides and secondary parts |
| Taara gold | #f5c211 | Exactly one part per icon |

- Gold is the one colour every Taara icon shares. It marks the part that matters most:
  the peak, the sun, the ribbon, the total, the thing kept inside (kit rules 4 and 7).
- Never add a fourth colour.

## 4. Shapes come from the kit

- Lines are 7 to 8 px pills with round ends: the kit's 1.8 px icon line at 4× (kit rule 8).
- Corners use the kit scale: pill, 12, 8, 4 (kit rule 2).
- An outer corner is never tighter than the inner corner plus the gap (kit rule 3).
- Where gold sits on top of white, a 4 to 5 px ring in the tile colour separates them.

## 5. Flat and still

- Flat shapes only. No gloss, glass, glow, shadows or 3D.
- The only gradient is the tile's.

## 6. Contrast

- Mark on tile: 4.5:1 or more. Syahi gives 13.4:1.
- Gold on tile: 3:1 or more. Syahi gives 8.8:1 (kit rule 8).

## 7. The 16 px symbol

- Each app has a 16 px symbolic icon in the kit's icon style: 1.8 px lines,
  round caps and joins, one colour (#2e3436, recoloured by the desktop).
- The gold part of the full icon becomes the symbol's filled shape.
- File names: `io.github.taara_apps.<App>.svg` and `io.github.taara_apps.<App>-symbolic.svg`.

## 8. Light, dark and small

- Check every icon on #f1f3f5 and on #000.
- Check every icon at 128, 64, 32 and 16 px. At 32 px the mark and its gold part must still read.

## 9. Private and honest

- No AI symbols: no sparkles, brains, wands or network dots (kit rule 12).
- No cloud or upload symbols for apps that work on your device (kit rule 11).
- No other company's logo, mascot or shape.

## The marks

| App | Does | Name means | Mark | Quiet hint | Gold |
| --- | --- | --- | --- | --- | --- |
| Raag | Music player | Melody | Sound bars from loud to quiet | Their outline is a play button | The loudest bar |
| Din | Calendar | Day | A sun rising over the horizon | Rows of dots, like days | The sun |
| Panna | Notes | Page | A page with a turned corner | Lines of writing | The ribbon that keeps your place |
| Yaad | Photos | Memory | A sun rising past a frame | A photo frame with a hill | The sun |
| Abhi | Now Bar | Now | A line of time, filled up to a point | It sits in a bar, like the top bar | The point where you are |
| Lekha | Money tracker | Account | Entries over a line | The total is a coin | The coin |
| Peti | Tools | Box | A box with its lid lifted | The lid has a handle, like a toolbox | The thing kept inside |

## Checklist

For each icon, check:

1. Tile is the 112 px Syahi squircle with an 8 px margin and a 10 % edge.
2. One abstract mark, inside the centre 84 × 84 px, from the name's meaning.
3. The mark has one quiet hint of what the app does.
4. Only warm white, quiet white and one gold part.
5. Mark ≥ 4.5:1 and gold ≥ 3:1 on the tile.
6. Lines are pills, corners nest.
7. No shadow, gloss or extra gradient.
8. A 16 px symbol exists, with the gold part as its filled shape.
9. Reads at 32 px on light and black.
