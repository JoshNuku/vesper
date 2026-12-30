"""The Vesper account: one post a day about a real film or show.

It is always shown with a Bot label, says only what TMDB's data says, and never
rates anything or claims to have watched it. There is no AI in here.
"""
from datetime import date, timedelta, timezone

from db import add_comment, claim_alert, ensure_bot, get_titles_posted_by, release_alert

UID = "vesper"
NAME = "Vesper"
PHOTO = "/images/avatars/vesper.svg"
MORNING = 8  # UTC
ANNIVERSARIES = (50, 40, 30, 25, 20, 15, 10, 5)
ENOUGH_VOTES = 3000


def _films(get, **filters):
    return get("discover/movie", include_adult="false", sort_by="popularity.desc", **filters).get("results", [])


def _us_releases(get, kind, first, last, **filters):
    """TMDB release types: 3 is a wide cinema release, 4 is digital."""
    found = _films(get, region="US", with_release_type=kind,
                   **{"release_date.gte": str(first), "release_date.lte": str(last)}, **filters)
    return [f for f in found if str(first) <= (f.get("release_date") or "") <= str(last)]


def _trending(day, question):
    """Trending lists include titles that aren't out, which nobody can have seen."""
    def text(item):
        if (item.get("release_date") or item.get("first_air_date") or "") > str(day):
            return "Trending this week, and not out yet. Save it to get an alert."
        return f"Trending this week. {question}"
    return text


def trending_film(get, day):
    return "movie", get("trending/movie/week").get("results", []), _trending(day, "Have you seen it?")


def new_at_home(get, day):
    recent = {"primary_release_date.gte": str(day - timedelta(days=365))}  # not old films being sold again
    return "movie", _us_releases(get, 4, day - timedelta(days=6), day, **recent), lambda f: "New to rent or stream in the US this week."


def trending_show(get, day):
    return "tv", get("trending/tv/week").get("results", []), _trending(day, "Are you watching it?")


def coming_soon(get, day):
    def text(film):
        when = date.fromisoformat(film["release_date"])
        return f"In US cinemas from {when.day} {when:%B}. Save it to get an alert."
    return "movie", _us_releases(get, 3, day + timedelta(days=2), day + timedelta(days=30)), text


def out_today(get, day):
    return "movie", _us_releases(get, 3, day, day), lambda f: f"Out in US cinemas on {day.day} {day:%B}."  # still true when read later


def well_rated(get, day):
    films = get("movie/top_rated", page=day.isocalendar()[1] % 10 + 1).get("results", [])
    films = [f for f in films if f["vote_count"] >= ENOUGH_VOTES]
    return "movie", films, lambda f: f"Rated {f['vote_average']:.1f} out of 10 by {f['vote_count']:,} people on TMDB. Seen it?"


def anniversary(get, day):
    for years in ANNIVERSARIES:
        try:
            then = str(day.replace(year=day.year - years))
        except ValueError:  # 29 February
            continue
        films = _films(get, **{"primary_release_date.gte": then, "primary_release_date.lte": then, "vote_count.gte": 500})
        if films:
            return "movie", films, lambda f: f"First out {years} years ago, on {day.day} {day:%B} {day.year - years}."
    return "movie", [], None


# Monday first. The last two fill in when a day has nothing new to say.
WEEK = (trending_film, new_at_home, trending_show, coming_soon, out_today, well_rated, anniversary)
SPARE = (trending_film, well_rated)


def choose(get, day, used):
    """(media type, id, words) for the day's post, or None."""
    for source in (WEEK[day.weekday()], *SPARE):
        try:
            kind, found, words = source(get, day)
            for item in found:
                if item.get("poster_path") and not item.get("adult") and (item["id"], kind) not in used:
                    return kind, item["id"], words(item)
        except Exception as e:
            print(f"[BOT] {source.__name__}: {type(e).__name__}")
    return None


def post_daily(get, now):
    """Post once a day, in the morning. The very first post doesn't wait."""
    now = now.astimezone(timezone.utc)
    used = get_titles_posted_by(UID)
    if used and now.hour < MORNING:
        return False
    key = f"post:{now.date()}"
    if not claim_alert(UID, key):
        return False
    posted = False
    try:
        choice = choose(get, now.date(), used)
        if choice:
            kind, tmdb_id, words = choice
            ensure_bot(UID, NAME, PHOTO)
            posted = add_comment(UID, tmdb_id, words, media_type=kind)
    finally:
        if not posted:
            release_alert(UID, key)
    return posted
