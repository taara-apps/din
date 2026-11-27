# NotesLayout

Panna's three panes: folders, note list and the open note. This is libadwaita's triple-pane layout: an `AdwOverlaySplitView` for the folder sidebar, holding an `AdwNavigationSplitView` for the note list and the editor.

## Widget tree

```
AdwApplicationWindow
└─ AdwToastOverlay
   └─ AdwOverlaySplitView                 folders (sidebar)
      ├─ sidebar: AdwToolbarView  ─ header: New Folder · "Panna"
      │                           ─ FolderTree
      └─ content: AdwNavigationSplitView
         ├─ sidebar: AdwToolbarView ─ header: folder name · Search
         │                          ─ NoteList
         └─ content: AdwToolbarView ─ header: note title (+ "Saved") · Format · Info · primary menu
                                    ─ NoteEditor (or SketchCanvas for a sketch file)
```

## Breakpoints

| Window width | What changes |
| --- | --- |
| Wider than 860sp | All three panes visible |
| `max-width: 860sp` | Folder sidebar becomes an overlay (`collapsed`), toggled by the sidebar button or F9 |
| `max-width: 500sp` | The note list and editor become pages (`AdwNavigationSplitView` `collapsed`); opening a note pushes the editor, back returns to the list |

## Rules

- The primary menu lives in the editor's header bar (the rightmost one), as in every Taara app.
- New Note (Ctrl+N) is a button at the start of the note list's header bar; New Folder (Ctrl+Shift+N) at the start of the folder sidebar's header bar.
- The editor header shows the note title, with "Saved" as a quiet subtitle after each autosave. There is no Save button.
- Remember pane widths and which panes were open between launches.

## The consumer provides

The vault folder, the selected folder and the selected note.

## Tokens

`sidebar-bg` · `bg-window` · `bg-view` · `sidebar-width` · `header-bar-height`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
