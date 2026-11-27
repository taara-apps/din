# Reminder

System notifications, such as Din's event reminders. API: `GNotification` sent with `g_application_send_notification()`, so it works through the Flatpak portal.

## Recipe

- Title: the thing itself ("Dinner with Priya"), not the app name or "Reminder".
- Body: when and where, on one line ("20:00 to 22:00 · Byward Market").
- Default action (clicking the notification) opens the item in the app.
- At most two buttons, verbs in header capitalisation: "Snooze 10 Minutes", "Open".
- Use the same notification ID for the same item, so a changed event replaces its reminder instead of stacking.

## Rules

- Only notify about things the person asked for: event reminders in Din. Raag and Yaad don't send notifications for their own background work (a finished scan, an import); they show it in the app.
- Respect Do Not Disturb by using the normal priority, and `urgent` only for something that starts now and was set as important.

## The consumer provides

Title, body, the default action and up to two button actions.

## Tokens

`popover-bg` · `radius-dialog` · `separator`

In apps, libadwaita draws this component and these values come from the theme. The tokens drive the mockups, custom-drawn widgets and the website, and say which theme value each part uses.
