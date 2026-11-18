# AppWindow

The window skeleton every Taara app uses: a header bar on top, one content area, and an optional bar at the bottom.

## Widget tree

```
AdwApplicationWindow
└─ AdwToastOverlay
   └─ AdwToolbarView
      ├─ top bar: AdwHeaderBar
      ├─ content: your page (often inside AdwClamp or a split view)
      └─ bottom bar (optional): AdwViewSwitcherBar or a now-playing bar
```

Library apps (Raag, Yaad, Din) put an `AdwNavigationSplitView` as the content, with its own `AdwToolbarView` in each pane. See Sidebar.

## Rules

- One `AdwApplicationWindow` per window. Never `GtkWindow` with a custom title bar.
- The toast overlay wraps everything so toasts appear above every page.
- Default size 900 × 640; the app must still work at 360 × 294 (GNOME's smallest supported size). Use `AdwBreakpoint` to adapt, never a second layout file.
- Text content and settings lists sit in an `AdwClamp` (maximum size 600) so lines never get too long.
- No custom title bar colours, gradients or backgrounds. The window background is Adwaita's (`surface-100` in mockups).

## The consumer provides

The window title (the app name), the header bar contents (see HeaderBar) and the page.
