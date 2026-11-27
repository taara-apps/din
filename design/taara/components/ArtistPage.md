# ArtistPage

An artist's page: their top songs and albums. A page pushed onto the `AdwNavigationView`, built from the DetailHeader pattern in its artist form, a TrackList and a MediaGrid.

## Layout

- Centred header: a round artist image (or a circle in the neutral fill with the `avatar-default-symbolic` style placeholder when there is none), name in `.title-1`, counts in muted text, then Play and Shuffle as pill buttons.
- Most Played: up to five songs as a TrackList, with Show All.
- Albums: a MediaGrid of cards, newest first, with the year as the subtitle.
- Appears On: albums by other artists that include this artist, when there are any.

## Rules

- Artist images come only from files in the music folder (an `artist.jpg` next to the albums). Raag never downloads images.
- Artists named in "feat." credits link to their own pages.
- The header bar's title shows the artist's name once the header scrolls away.

## The consumer provides

The artist, their songs with play counts, and their albums.

## Tokens

`avatar-size-artist` · `button-height-pill` · `radius-cover`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
