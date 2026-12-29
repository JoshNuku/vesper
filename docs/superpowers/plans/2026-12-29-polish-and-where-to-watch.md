# Polish and Where to Watch Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Posters lead, coming releases are obvious, and each title says where it can legally be watched.

**Architecture:** `python/titles.py` turns TMDB data into Coming up and For You lists. `web/titles.js` holds pure display logic, `web/ui.js` holds notices, confirmation and dialog focus. `app.js` renders with them.

**Tech Stack:** As the trust plan. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-29-trust-and-polish-design.md` (Pass 2, Where to watch)

## Global Constraints

- Keep the dark, minimal look, the typeface and the light theme.
- Coming up: next 30 days, soonest first, at most six, hidden when empty, dates cached six hours.
- For You: up to five recent titles, favouring highly rated; skip saved titles; say "Because you saved ...".
- JustWatch credit wherever providers are shown. No HydraHD or Dacify links anywhere.
- Notifications open the title in Vesper.

## Review Focus

- One title's TMDB lookup fails: the others still appear (Task 1).
- A title has no providers in the chosen country: say so (Task 2).
- Saving fails while offline: the change reverts and says so (Task 3).
- A device has no region in its language setting: fall back to US (Task 2).
- A countdown near midnight: whole calendar days, never negative (Task 2).

### Task 1: Data
**Files:** `python/titles.py`, `python/server.py`, `python/ntfy.py`, `python/checker.py`, `tests/test_titles.py`
**Produces:** `upcoming(items, get, today) -> list`, `recommend(items, scores, get) -> list`, `ntfy.title_url(media_type, tmdb_id) -> str | None`, `GET /api/upcoming`, `GET /api/for-you`.
- [x] Failing tests, implementation, passing tests, commit.

### Task 2: Display logic
**Files:** `web/titles.js`, `tests/web/titles.test.mjs`
**Produces:** `countdown(date, now)`, `homeRegion(languages)`, `watchOptions(details, country)`, `watchCountries(details, country)`, `titleFromUrl(search)`.
- [x] Failing tests, implementation, passing tests, commit.

### Task 3: Screens
**Files:** `web/ui.js`, `web/app.js`, `web/index.html`, `web/style.css`, `web/images/`
- [x] Cards, Coming up, notices with Undo, title page, For You, landing page, access fixes.
- [x] Check at phone, medium and desktop widths in both themes. Commit.
