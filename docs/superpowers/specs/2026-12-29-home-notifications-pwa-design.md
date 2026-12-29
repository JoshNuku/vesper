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
- ntfy: removed completely (later request, replacing the original plan to keep existing topics). The old `ntfy_topic` column stays unused in existing databases.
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

## Update: social-style feed (same day)

Asked for: "very simple to use, design it like Twitter" and "movie detail page too cluttered".

- One 620px column everywhere. Menu on the left on a computer, along the bottom on a phone.
- Home is a feed of posts by you and your friends. A post is a comment or a rating, about one title. One "Post" box replaces the separate rating and comment boxes.
- Posts can be liked. Comments can be replied to in place. A like notifies the author once, however often it is toggled.
- Ratings and comments now record whether they are about a film or a show, because TMDB numbers overlap. Older posts are matched to a saved title, then to TMDB.
- A title's page shows poster, facts, next date, Save / Post / Remind me, description, where to watch and posts. Genres, release dates, seasons and cast are under "More details".
- "You might like" moved from Home to Discover.
