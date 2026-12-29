"""Finds releases that are 7, 3 or 1 day away, or out today, and sends alerts."""
import os
from datetime import date, datetime

import requests

import alerts
from db import claim_alert, get_user_ids, init_db, load_watchlist, release_alert

DEFAULT_TMDB_API_KEY = "802b2c4b88ea1183e50e6b285a27696e"
TMDB_API_KEY = os.getenv("TMDB_API_KEY") or DEFAULT_TMDB_API_KEY
WHEN = {0: "Out today", 1: "Out tomorrow", 3: "3 days to go", 7: "One week to go"}
MOVIE_RELEASES = {3: "Cinema Release", 4: "Digital Release"}


def calculate_days_until(target_date_str):
    try:
        return (datetime.strptime(target_date_str, "%Y-%m-%d").date() - date.today()).days
    except (TypeError, ValueError):
        return None


def alert_once(user_id, tmdb_id, media_type, title, release_format, release_date_str):
    """Send a countdown alert unless this user already had it."""
    days = calculate_days_until(release_date_str)
    if days not in WHEN:
        return False
    key = f"{tmdb_id}:{release_format}:{release_date_str}:{days}"[:255]
    if not claim_alert(user_id, key):
        return False
    sent = False
    try:
        sent = alerts.deliver(user_id, title, f"{WHEN[days]}: {release_format}",
                              url=alerts.title_path(media_type, tmdb_id), key=key, urgent=True)
    finally:
        if not sent:
            release_alert(user_id, key)
    return sent


def _tmdb(path):
    return requests.get(f"https://api.themoviedb.org/3/{path}", params={"api_key": TMDB_API_KEY}, timeout=10).json()


def release_dates(tmdb_id, media_type):
    """(what is releasing, date) pairs for one title."""
    if media_type == "movie":
        return [(MOVIE_RELEASES[r["type"]], (r.get("release_date") or "").split("T")[0])
                for country in _tmdb(f"movie/{tmdb_id}/release_dates").get("results", [])
                if country.get("iso_3166_1") == "US"
                for r in country.get("release_dates", []) if r.get("type") in MOVIE_RELEASES]
    episode = _tmdb(f"tv/{tmdb_id}").get("next_episode_to_air")
    if not episode:
        return []
    season, number = episode.get("season_number"), episode.get("episode_number")
    name = f"Season {season} Premiere" if number == 1 else f"Season {season} Ep {number}"
    if episode.get("name"):
        name += f" ('{episode['name']}')"
    return [(name, episode.get("air_date"))]


def check_releases_for_user(user_id):
    sent = 0
    for item in load_watchlist(user_id=user_id):
        tmdb_id, media_type = item.get("tmdb_id"), item.get("type", "movie")
        try:
            for release_format, day in release_dates(tmdb_id, media_type):
                sent += bool(alert_once(user_id, tmdb_id, media_type, item.get("title", "Untitled"), release_format, day))
        except Exception as e:
            print(f"[RELEASE CHECK] {media_type} {tmdb_id}: {type(e).__name__}")
    return sent


def check_releases():
    total = sum(check_releases_for_user(uid) for uid in get_user_ids())
    print(f"[RELEASE CHECK] {date.today()}: {total} alert(s) sent")
    return total


if __name__ == "__main__":
    init_db()
    check_releases()
