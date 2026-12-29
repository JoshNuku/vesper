# Home, notifications and install

**Asked for:** "clean the app, notifications, make it into a pwa if possible, like the circle app, make it simple and useful."

Circle (the community app) is organised around a home feed and a notifications tab. We borrow that structure, not its branding.

## What changes

- **Four tabs:** Home, Watchlist, Discover, Friends. The header holds a bell with an unread count and the avatar. Theme and About move into Settings.
- **Home:** what's coming up, what friends saved, rated and said, and suggestions. A run of saves by one friend on one day is one entry.
- **Watchlist:** All, Movies, TV, Activity. Activity is reminders, ratings and comments in one list.
- **Notifications:** every alert is kept in an inbox and pushed to each device where the person turned notifications on.
- **Welcome:** one screen instead of three. Settings save as they are changed.
- **Install:** manifest, icons and a service worker. Offline, the app opens and shows the last saved watchlist.

## Rules

- No new required settings. The push signing key is made once and kept in the database.
- ntfy: new accounts don't get a topic. Existing topics keep receiving alerts until the person turns ntfy off.
- Someone without a topic must never fall back to a shared public topic.
- Push endpoints come from the browser, so the server only posts to known push services.
- Signing out stops notifications on that device and clears its offline copy.
- The service worker never stores API replies.
- A failed push is retried, but the inbox shows the alert once.

## Approaches

1. Web push with an inbox, ntfy kept for those who have it (chosen: one tap, nobody loses alerts).
2. Remove ntfy: less code, but current users go silent until they return.
3. Firebase Cloud Messaging: needs a new key and service account.

## Not included

A native app, group spaces, direct messages, background sync.
