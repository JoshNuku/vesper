"""Builds the Coming up and For You lists from TMDB data."""
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

UPCOMING_DAYS = 30
UPCOMING_LIMIT = 6
CACHE_SECONDS = 6 * 3600
RECENT_TITLES = 10
MAX_SEEDS = 5
MAX_SUGGESTIONS = 20
UNRATED_SCORE = 3
# TMDB release types: 2 and 3 are cinemas (limited and wide), 4 is digital
RELEASE_KINDS = {2: "cinema", 3: "cinema", 4: "digital"}
LABELS = {"cinema": "In cinemas", "digital": "Digital release"}

_dates_cache = {}


class Unavailable(Exception):
    """TMDB answered none of the lookups."""


def clear_cache():
    _dates_cache.clear()


def movie_releases(results, country):
    """(kind, date, country) for one country, or for the US if it lists none."""
    for code in (country, "US"):
        listed = [r for entry in results if entry.get("iso_3166_1") == code
                  for r in entry.get("release_dates", []) if r.get("type") in RELEASE_KINDS and r.get("release_date")]
        if listed:
            wide = any(r["type"] == 3 for r in listed)
            return [(RELEASE_KINDS[r["type"]], r["release_date"][:10], code)
                    for r in listed if not (wide and r["type"] == 2)]
    return []


def mark_country(label, code, wanted):
    """Say so when the date is not from the person's own country."""
    return label if code == wanted else f"{label} ({code})"


def _episode_dates(details):
    episode = details.get("next_episode_to_air")
    if not episode or not episode.get("air_date"):
        return []
    return [(episode["air_date"], f"Season {episode.get('season_number')}, episode {episode.get('episode_number')}")]


def aired(details):
    """Every (season, episode) shown so far, in order, without the specials."""
    last = details.get("last_episode_to_air") or {}
    end = (last.get("season_number") or 0, last.get("episode_number") or 0)
    found = [(s["season_number"], n) for s in details.get("seasons") or [] if s.get("season_number")
             for n in range(1, (s.get("episode_count") or 0) + 1)]
    return [e for e in sorted(found) if e <= end]


def _left(details, done):
    """What has been shown since the furthest episode they've seen."""
    seen = max((tuple(e) for e in done if e[0]), default=(0, 0))
    return [e for e in aired(details) if e > seen]


def next_episode(details, done):
    return next(iter(_left(details, done)), None)


def episodes_behind(details, done):
    return len(_left(details, done))


def _release_info(item, get):
    """What TMDB says: (date, label) pairs for a show, every country's dates for a film."""
    kind = "tv" if item.get("type") == "tv" else "movie"
    key = (kind, item["tmdb_id"])
    saved = _dates_cache.get(key)
    if saved and time.monotonic() < saved[0]:
        return saved[1]
    if kind == "tv":
        info = _episode_dates(get(f"tv/{item['tmdb_id']}"))
    else:
        details = get(f"movie/{item['tmdb_id']}", append_to_response="release_dates")
        info = (details.get("release_dates") or {}).get("results", [])
    _dates_cache[key] = (time.monotonic() + CACHE_SECONDS, info)
    return info


def _release_dates(item, get, country):
    dates = _release_info(item, get)
    if item.get("type") != "tv":
        dates = [(day, mark_country(LABELS[kind], code, country)) for kind, day, code in movie_releases(dates, country)]
    return [(date.fromisoformat(day), label) for day, label in dates]


def try_each(work, items):
    """Run work(item) for every item at once. A failure gives None for that item only."""
    def attempt(item):
        try:
            return work(item)
        except Exception as e:
            print(f"[TMDB ERROR] {item.get('type')}/{item.get('tmdb_id')}: {type(e).__name__}")
            return None
    if not items:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(attempt, items))


def upcoming(items, get, today, country=None):
    """Each title's next release within the window, soonest first."""
    first, last = today, today + timedelta(days=UPCOMING_DAYS)
    found = []
    for item, dates in zip(items, try_each(lambda i: _release_dates(i, get, country), items)):
        due = [(day, label) for day, label in dates or [] if first <= day <= last]
        if due:
            day, label = min(due)
            found.append({
                "tmdb_id": item["tmdb_id"], "type": item.get("type"), "title": item.get("title"),
                "poster_path": item.get("poster_path"), "date": day.isoformat(), "label": label,
            })
    return sorted(found, key=lambda f: f["date"])[:UPCOMING_LIMIT]


def recommend(items, scores, get):
    """Suggestions shared by the most seeds come first. Items must be newest first."""
    seeds = sorted(items[:RECENT_TITLES], key=lambda i: -scores.get(i["tmdb_id"], UNRATED_SCORE))[:MAX_SEEDS]
    if not seeds:
        return []

    def kind(item):
        return "tv" if item.get("type") == "tv" else "movie"

    answers = try_each(lambda s: get(f"{kind(s)}/{s['tmdb_id']}/recommendations"), seeds)
    if all(answer is None for answer in answers):
        raise Unavailable()

    saved = {i["tmdb_id"] for i in items}
    suggestions = {}
    for seed, answer in zip(seeds, answers):
        for result in (answer or {}).get("results", []):
            if result["id"] in saved:
                continue
            entry = suggestions.setdefault(result["id"], {"media_type": kind(seed), **result, "because": []})
            entry["because"].append(seed.get("title"))
    ranked = sorted(suggestions.values(), key=lambda s: (-len(s["because"]), -(s.get("vote_average") or 0)))
    return ranked[:MAX_SUGGESTIONS]
