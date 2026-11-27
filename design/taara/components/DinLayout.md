# DinLayout

Din's window: calendars and a small month on the left, the chosen view on the right. Widgets: an `AdwOverlaySplitView` for the sidebar, an `AdwToolbarView` for the view, and an `AdwViewStack` holding Month, Week and Agenda.

## Widget tree

```
AdwApplicationWindow
└─ AdwToastOverlay
   └─ AdwOverlaySplitView
      ├─ sidebar: AdwToolbarView ─ header: New Event · "Din"
      │                          ─ mini month (GtkCalendar) · CalendarList
      └─ content: AdwToolbarView ─ header: Today · Month/Week/Agenda (round AdwToggleGroup) · Search · primary menu
                                 ─ range title with previous and next
                                 ─ AdwViewStack: CalendarView (month), WeekView, AgendaView
```

## Breakpoints

| Window width | What changes |
| --- | --- |
| `max-width: 860sp` | The sidebar becomes an overlay, toggled by the sidebar button or F9 |
| `max-width: 550sp` | Week view shows 3 days; the month view shows dots instead of chips with the selected day's events underneath |
| `max-width: 400sp` | The toggle group moves to the bottom bar (`AdwViewSwitcherBar`); Agenda becomes the default view |

## Rules

- New Event (Ctrl+N) is at the start of the sidebar's header bar; when the sidebar is hidden, it moves to the content header's end.
- The range title says exactly what is shown: "November 2026", "9 to 13 November", "Today and the next 30 days".
- Today (T) returns to the current date in the current view. Previous and next (Page Up, Page Down, or Alt+Left and Alt+Right) move one month, week or agenda page.
- Remember the last view and whether the sidebar was open.

## The consumer provides

The calendars, the events for the visible range and the selected date.

## Tokens

`sidebar-bg` · `bg-window` · `header-bar-height` · `sidebar-width`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
