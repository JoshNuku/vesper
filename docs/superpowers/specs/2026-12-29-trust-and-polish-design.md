# Vesper refresh: trust, polish and Where to watch

Status: awaiting approval

## Why

Make Vesper safe to open to people beyond close friends, and make it look
finished. The audience hasn't been stated; this assumes a small public app
that people reach by link, mostly on phones.

**Goals:** nobody can act as someone else; each alert arrives once; posters
lead the interface; "where can I watch this?" has a real answer.

**Non-goals:** new frameworks, a rewrite, native apps, new social features.

**Must not happen:** existing users losing lists, ratings, comments or
friends, or silently losing their notifications.

## Approaches

1. **Improve the current app in place (chosen).** Python server, plain
   JavaScript, SQLite locally and Postgres on Render. Smallest risk to live
   data. The large files get split only where this work touches them.
2. **Move to FastAPI and React.** Tidier long term, but weeks of re-creating
   what works before any user sees a benefit.
3. **Visual refresh only.** Fastest, but leaves accounts open to anyone.

The outline of approach 1 was agreed in conversation. Details marked *(call)*
below are the author's and open to change.

## Pass 1: Trust

**Sign-in is checked.** The browser sends its Firebase ID token with every
private request. The server verifies signature, expiry and project, using
`google-auth`, and takes the user ID from the token only. IDs in the body, URL
or `X-User-Id` are ignored. Missing or bad token: 401. Without a signed-in
session the app shows the landing page; a cached profile alone is not enough.
The email-prompt demo login, the `default_user` guest list and the browser-side
Firebase config override are removed. *(call)*

**Who can see what**

| Data | Visible to |
|---|---|
| Email, notification topic, reminders, settings | The owner only |
| Watchlist | Owner, friends, and signed-in users if the profile is public |
| Name and photo in search | Signed-in users, if the profile is public |
| Reviews and comments on a title | Signed-in users |
| Discover, search, title details | Anyone |

Only public profiles can be newly added as friends. Existing friendships stay.
Search matches display names, not email addresses. *(call)*

**Topics stay private.** ntfy topics work like passwords: anyone who knows one
can read and send to it. The API stops returning other people's topics, and the
browser stops sending to them; the server sends everything. New users get a
random topic. Existing topics, which can be guessed from user IDs, keep working
so nobody loses alerts; Settings shows a prompt to generate a private one and
resubscribe. *(call)*

**Names and text are safe.** User text is never placed in inline click
handlers. Affected buttons use event listeners and data attributes, and
`escapeHtml` also escapes single quotes. Image URLs are limited to http(s).

**Alerts go out once.** A `sent_alerts` table has a unique key of user, title,
release and countdown day. A row is claimed before sending and released if
sending fails, so overlapping checks cannot double up and failures retry.
Adding a title no longer sends a push, since the app already confirms it.
*(call)* The daily GitHub job only pings the live server instead of running a
second checker.

**Reminders fire at the right time.** They are currently compared with the
server's clock, which is wrong outside its time zone. The browser will send
UTC; existing reminders are read as UTC, matching when they would fire on a
UTC server. A reminder is marked sent only after it sends. Editing one updates
it in place rather than deleting it first.

**Server basics.** Handle requests in parallel, time out TMDB calls, accept
only `movie` or `tv` plus a numeric ID for titles, drop the open cross-origin
header, and return generic errors to browsers.

## Pass 2: Polish

Keep the dark, minimal look, the typeface and the light theme.

    My Watchlist  8
    COMING UP
    [poster] Harry Potter  S1 E3        in 5 days
    [poster] Some Film     In cinemas   in 12 days

    [All] [Movies] [TV] [Reminders] [Ratings] [Comments]
    +--------+ +--------+ +--------+
    | poster | | poster | | poster |
    |     (v)| |     (v)| |     (v)|   (v) = saved, tap to remove
    +--------+ +--------+ +--------+
    Title      Title      Title
    2026       2026       2026

- **Cards:** poster, title, year, rating and one save button. Synopsis, ID and
  other actions live on the title page.
- **Coming up:** next episodes and US cinema or digital dates in the next 30
  days, soonest first, at most six. Hidden when empty. Dates are cached for six
  hours. *(call)*
- **Messages:** small in-app notices replace pop-ups. Removing a title offers
  Undo. "Save Watchlist" goes away; a failed save reverts and says so.
- **For You:** combine suggestions from up to five recent titles, favouring
  highly rated ones; rank by how often a suggestion recurs, skip saved titles,
  and say "Because you saved ...".
- **Landing page:** real app screenshots replace the stock faces, with one
  sign-in button.
- **Access and layout:** the logo stays on one line, zoom works, controls have
  labels and visible focus, dialogs hold focus, reduced motion is respected.

## Where to watch

Each title page lists subscription, free, rent and buy services from TMDB's
watch-provider data, with the JustWatch credit TMDB requires. The country
starts from the browser's region and can be changed; the choice is remembered
on that device. If nothing is listed, it says so. The link goes to TMDB's watch
page for that title, because TMDB does not supply direct service links.

This replaces every HydraHD link, including those in notifications, calendar
entries and landing copy. Notifications open the title in Vesper instead.
Dacify was considered and ruled out: it offers films still in cinemas and loads
video from third-party embed hosts.

## Data and rollout

Database changes only add things; no existing rows are deleted. No new
settings are required. `FIREBASE_PROJECT_ID` is optional and defaults to the
current project. Server and browser changes must deploy together; anyone with
an old tab open has to refresh. Work stays on `feat/trust-and-polish`.

## Checking it

Automated tests cover token checks, one user attempting to change another's
data, visibility rules, hidden topics, one-time alerts with failure retry, and
UTC reminders. Tests use fake ntfy and sign-in services, so nothing real is
sent. Then a browser check at phone, medium and desktop widths in both themes.
Postgres migrations need a check against a disposable database; if none is
available, that is reported as untested. Real Google sign-in needs the owner.
