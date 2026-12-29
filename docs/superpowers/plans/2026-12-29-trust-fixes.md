# Trust Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nobody can act as, or read private data of, another user, and every alert arrives once at the right time.

**Architecture:** The server derives identity only from a verified Firebase ID token. Visibility rules and the alert ledger live in the database layer. The browser sends tokens through one `apiFetch` helper and never contacts another user's ntfy topic.

**Tech Stack:** Python 3.11, `http.server`, SQLite/PostgreSQL, `google-auth`, plain JavaScript, `unittest`, `node --test`.

**Spec:** `docs/superpowers/specs/2026-12-29-trust-and-polish-design.md` (Pass 1). Pass 2 and Where to watch get their own plan.

## Global Constraints

- Keep the current stack; SQLite locally, Postgres on Render.
- Database changes only add; no existing rows are deleted.
- No new required settings. `FIREBASE_PROJECT_ID` defaults to `swivel-ec2db`.
- Missing or bad token: 401. Not allowed: 403.
- Tests never contact ntfy, Google or TMDB.
- Existing ntfy topics keep working.

## Review Focus

- A name containing `'` or markup: buttons work and nothing executes (Task 5).
- A friend whose profile is later made private: still sees the list (Task 2).
- ntfy is down when an alert is due: it is retried next check (Task 3).
- The token expires while a tab is open: one refresh and retry (Task 5).
- An existing reminder with no time zone: read as UTC (Task 3).

---

### Task 1: Verified identity

**Files:** Create `python/auth.py`, `tests/test_auth.py`; modify `requirements.txt`

**Interfaces:** Produces `verify_token(header: str | None) -> dict` returning `{"uid", "email", "name", "picture"}`, raising `AuthError`.

- [x] Test: no header, a non-Bearer header, and a verifier `ValueError` each raise `AuthError`; valid claims `{"sub": "u1", "email": "a@b.c"}` give `uid == "u1"`; the verifier receives audience `swivel-ec2db`; wrong `iss` raises `AuthError`.
- [x] Run `python -m unittest tests.test_auth`; expect an import failure.
- [x] Implement with `google.oauth2.id_token.verify_firebase_token`; issuer must be `https://securetoken.google.com/<project>`. Add `google-auth>=2.29.0`.
- [x] Run again; expect OK. Commit.

### Task 2: Visibility rules and private topics

**Files:** Modify `python/db.py`; create `tests/test_db.py`

**Interfaces:** Produces `are_connected(a: str, b: str) -> bool`, `can_view_watchlist(viewer: str, owner: str) -> bool`, `new_topic() -> str`. `manage_connection` returns `False` when a new target is not public.

- [x] Test: a stranger cannot view a private list; owner and friend can; anyone can view a public one; making a profile private keeps friend access.
- [x] Test: `get_public_users` rows have exactly `uid`, `display_name`, `photo_url`; an email query finds nobody.
- [x] Test: new users' topics match `^vesper-[A-Za-z0-9_-]{20,}$` and do not contain the uid; syncing an existing user leaves their topic unchanged.
- [x] Run `python -m unittest tests.test_db`; expect failures. Implement; `new_topic` uses `secrets.token_urlsafe(18)`. Run; expect OK. Commit.

### Task 3: Alerts once, reminders on time

**Files:** Modify `python/db.py`, `python/checker.py`; create `tests/test_alerts.py`

**Interfaces:** Produces `claim_alert(user_id: str, alert_key: str) -> bool`, `release_alert(user_id: str, alert_key: str) -> None`, `to_utc(value: str) -> str` (`YYYY-MM-DD HH:MM:SS`, `ValueError` if invalid), `update_custom_reminder(reminder_id: int, user_id: str, remind_at: str, note: str) -> bool`. Alert key: `tmdb_id:release_format:date:days`.

- [x] Test: a second claim is `False`; after release it is `True`; ten threads claiming one key yield exactly one `True`.
- [x] Test: two release checks send once; a failed send is retried by the next check.
- [x] Test: `to_utc("2026-01-01T20:00:00+02:00") == "2026-01-01 18:00:00"`; a value without a zone is unchanged; due reminders use UTC; another user cannot update a reminder; reminders returned by the API end in `Z`.
- [x] Run `python -m unittest tests.test_alerts`; expect failures. Implement table `sent_alerts(user_id, alert_key, sent_at, PRIMARY KEY(user_id, alert_key))`. Run; expect OK. Commit.

### Task 4: Enforce the rules in the server

**Files:** Modify `python/server.py`, `.github/workflows/daily_check.yml`; create `tests/test_server.py`

**Interfaces:** Consumes Tasks 1-3. Produces `POST /api/reminders/update` with `{reminder_id, remind_at, note}`. Private endpoints ignore any caller-supplied user ID; `GET /api/watchlist?user_id=` names the list's owner only.

- [x] Test over real HTTP with a fake verifier and sender: every private endpoint gives 401 without a token; a caller sending another user's ID changes only their own data; a private list gives a stranger 403; responses never hold another user's email or topic; discover needs no token.
- [x] Test: `/api/details` with type `../x` or a non-numeric ID gives 400; no `Access-Control-Allow-Origin`; a slow request does not block another; an upstream error does not reveal the API key.
- [x] Test: adding a title sends nothing; a reminder is marked sent only after a successful send.
- [x] Run `python -m unittest tests.test_server`; expect failures. Implement with `ThreadingHTTPServer`. Remove guest migration and `/api/watch-url`. The daily workflow only pings the live endpoint. Run; expect OK. Commit.

### Task 5: Match it in the browser

**Files:** Create `web/safe.js`, `tests/web/safe.test.mjs`; modify `web/app.js`, `web/index.html`

**Interfaces:** Produces `escapeHtml(value): string`, `safeImageUrl(value, fallback): string`, `apiFetch(path, options): Promise<Response>`.

- [x] Test: `escapeHtml("O'Brien")` is `O&#39;Brien`; `javascript:` and `data:` image URLs return the fallback; `apiFetch` adds the bearer token and, after a 401, refreshes once and retries once.
- [x] Run `node --test tests/web/safe.test.mjs`; expect failure, implement, expect pass.
- [x] Move all private calls to `apiFetch`; wait for Firebase before showing the app; remove demo login, config override and pushes to other users.
- [x] Replace inline handlers that carry user or TMDB text with `data-action` attributes and one delegated listener.
- [x] Send reminders as UTC, display them locally, and edit in place. Add "Generate private topic" to Settings.
- [x] Check in the browser with a friend named `O'Brien <img src=x onerror=alert(1)>`: View Watchlist and Connect work and no script runs. Commit.
