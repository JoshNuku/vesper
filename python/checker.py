"""Sends release alerts: films and new seasons a week before and on the day, other episodes on the day."""
import os
from datetime import date, datetime

import requests

import alerts
import titles
import watching
from db import claim_alert, get_user, get_user_ids, init_db, load_watchlist, release_alert

DEFAULT_TMDB_API_KEY = "802b2c4b88ea1183e50e6b285a27696e"
TMDB_API_KEY = os.getenv("TMDB_API_KEY") or DEFAULT_TMDB_API_KEY
FAR_BEHIND = 3  # episodes. Someone this far back doesn't want to hear about the newest one
WHEN = {0: "Out today", 7: "One week to go"}
MOVIE_RELEASES = {"cinema": "Cinema Release", "digital": "Digital Release"}


def calculate_days_until(target_date_str):
    try:
        return (datetime.strptime(target_date_str, "%Y-%m-%d").date() - date.today()).days
    except (TypeError, ValueError):
        return None


def alert_once(user_id, tmdb_id, media_type, title, release_format, release_date_str, on_the_day_only=False):
    """Send a countdown alert unless this user already had it."""
    days = calculate_days_until(release_date_str)
    if days not in WHEN or (on_the_day_only and days):
        return False
    key = f"{tmdb_id}:{release_format}:{release_date_str}:{days}"[:255]
    if not claim_alert(user_id, key):
        return False
    sent = False
    try:
        friends = watching.watching_with(user_id, tmdb_id, media_type)
        company = f". You're watching with {' and '.join(friends)}" if friends else ""
        sent = alerts.deliver(user_id, title, f"{WHEN[days]}: {release_format}{company}",
                              url=alerts.title_path(media_type, tmdb_id), key=key)
    finally:
        if not sent:
            release_alert(user_id, key)
    return sent


def _tmdb(path):
    return requests.get(f"https://api.themoviedb.org/3/{path}", params={"api_key": TMDB_API_KEY}, timeout=10).json()


def release_dates(tmdb_id, media_type, country):
    """(what is releasing, date, whether to alert on the day only) for one title."""
    if media_type == "movie":
        results = _tmdb(f"movie/{tmdb_id}/release_dates").get("results", [])
        return [(titles.mark_country(MOVIE_RELEASES[kind], code, country), day, False)
                for kind, day, code in titles.movie_releases(results, country)]
    episode = _tmdb(f"tv/{tmdb_id}").get("next_episode_to_air")
    if not episode:
        return []
    season, number = episode.get("season_number"), episode.get("episode_number")
    name = f"Season {season} Premiere" if number == 1 else f"Season {season} Ep {number}"
    if episode.get("name"):
        name += f" ('{episode['name']}')"
    return [(name, episode.get("air_date"), number != 1)]


def far_behind(user_id, tmdb_id):
    done = watching.episodes(user_id, tmdb_id)
    return bool(done) and titles.episodes_behind(_tmdb(f"tv/{tmdb_id}"), done) >= FAR_BEHIND


def check_releases_for_user(user_id):
    sent = 0
    country = (get_user(user_id) or {}).get("country")
    for item in load_watchlist(user_id=user_id):
        tmdb_id, media_type = item.get("tmdb_id"), item.get("type", "movie")
        try:
            for release_format, day, on_the_day_only in release_dates(tmdb_id, media_type, country):
                if on_the_day_only and calculate_days_until(day) == 0 and far_behind(user_id, tmdb_id):
                    continue
                sent += bool(alert_once(user_id, tmdb_id, media_type, item.get("title", "Untitled"),
                                        release_format, day, on_the_day_only))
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
