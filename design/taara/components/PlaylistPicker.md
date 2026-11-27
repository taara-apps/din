# PlaylistPicker

Adding songs to playlists from a menu, and making a new playlist on the way. A `GtkPopover` opened from "Add to Playlist" in the ContextMenu, with a `GtkSearchEntry` and a list of `GtkCheckButton` rows.

## Rules

- Each playlist shows a check when every selected song is already in it, and a partial check when some are. Clicking adds or removes at once; a Toast confirms "Added to Evening Ragas" with Undo.
- The search entry appears once there are more than eight playlists.
- New Playlist… opens a small FormDialog (Name, then Create) and adds the songs to the new playlist.
- Playlists are saved as standard `.m3u8` files in Raag's data folder, so other players can read them, and can be exported to any folder.

## The consumer provides

The playlists and the songs being added.

## Tokens

`popover-bg` · `entry-bg` · `accent-bg` · `radius-card`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
