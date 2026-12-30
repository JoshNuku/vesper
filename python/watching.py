"""What people have watched, the episodes they're up to, and who they watch with."""
from datetime import datetime, timezone

from db import _query, clean_float, load_watchlist, remove_from_watchlist

FIELDS = ("tmdb_id", "type", "title", "poster_path", "vote_average", "release_year")


def _titles(rows):
    found = [dict(zip(FIELDS, row)) for row in rows]
    for item in found:
        item["vote_average"] = clean_float(item["vote_average"])
    return found


def load_watched(user_id):
    return _titles(_query(f"SELECT {', '.join(FIELDS)} FROM watched WHERE user_id = ? ORDER BY watched_at DESC;", (user_id,), fetch=True))


def mark_watched(user_id, item, keep=False):
    """Take it off the list unless told to keep it there. True if it was on the list."""
    kind = item["type"]
    _query("""INSERT INTO watched (user_id, tmdb_id, type, title, poster_path, vote_average, release_year, watched_at)
              VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id, tmdb_id, type) DO NOTHING;""",
           (user_id, int(item["tmdb_id"]), kind, str(item.get("title") or "Untitled")[:300], str(item.get("poster_path") or "")[:200],
            clean_float(item.get("vote_average")), str(item.get("release_year") or "")[:4],
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
    # The list holds one title per number, so check it is the same kind
    was_saved = any(i["tmdb_id"] == int(item["tmdb_id"]) and i["type"] == kind for i in load_watchlist(user_id))
    if was_saved and not keep:
        remove_from_watchlist(item["tmdb_id"], user_id)
    return was_saved


def unmark_watched(user_id, tmdb_id, kind):
    _query("DELETE FROM watched WHERE user_id = ? AND tmdb_id = ? AND type = ?;", (user_id, tmdb_id, kind))


# --- Episodes ---

def episodes(user_id, tmdb_id):
    return _query("SELECT season, episode FROM episodes WHERE user_id = ? AND tmdb_id = ? ORDER BY season, episode;",
                  (user_id, tmdb_id), fetch=True)


def set_episodes(user_id, tmdb_id, season, numbers, on):
    numbers = sorted(set(numbers))
    if on:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        rows = ", ".join(["(?, ?, ?, ?, ?)"] * len(numbers))
        _query(f"INSERT INTO episodes (user_id, tmdb_id, season, episode, seen_at) VALUES {rows} ON CONFLICT DO NOTHING;",
               [v for n in numbers for v in (user_id, tmdb_id, season, n, now)])
    else:
        _query(f"DELETE FROM episodes WHERE user_id = ? AND tmdb_id = ? AND season = ? AND episode IN ({', '.join('?' * len(numbers))});",
               [user_id, tmdb_id, season, *numbers])


def shows_started(user_id, limit=12):
    """Newest first."""
    return [r[0] for r in _query("SELECT tmdb_id FROM episodes WHERE user_id = ? GROUP BY tmdb_id ORDER BY MAX(seen_at) DESC LIMIT ?;",
                                 (user_id, limit), fetch=True)]


# --- Watching together ---

def plans(user_id, tmdb_id, kind):
    """{friend: 'sent', 'received' or 'yes'} for one title."""
    rows = _query("SELECT from_id, to_id, agreed FROM plans WHERE tmdb_id = ? AND type = ? AND (from_id = ? OR to_id = ?);",
                  (tmdb_id, kind, user_id, user_id), fetch=True)
    return {(to if frm == user_id else frm): "yes" if agreed else "sent" if frm == user_id else "received" for frm, to, agreed in rows}


def ask(user_id, friend, tmdb_id, kind):
    _query("INSERT INTO plans (from_id, to_id, tmdb_id, type) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING;", (user_id, friend, tmdb_id, kind))


def agree(user_id, friend, tmdb_id, kind):
    """True if this friend had asked."""
    return _query("UPDATE plans SET agreed = ? WHERE from_id = ? AND to_id = ? AND tmdb_id = ? AND type = ?;",
                  (True, friend, user_id, tmdb_id, kind)) == 1


def drop_plan(a, b, tmdb_id=None, kind=None):
    """One title, or everything the two had planned."""
    only, extra = (" AND tmdb_id = ? AND type = ?", (tmdb_id, kind)) if tmdb_id else ("", ())
    _query(f"DELETE FROM plans WHERE ((from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ?)){only};", (a, b, b, a, *extra))


def watching_with(user_id, tmdb_id, kind):
    """Names of the friends who said yes."""
    friends = [uid for uid, plan in plans(user_id, tmdb_id, kind).items() if plan == "yes"]
    if not friends:
        return []
    rows = _query(f"SELECT display_name FROM users WHERE uid IN ({', '.join('?' * len(friends))}) ORDER BY display_name;", friends, fetch=True)
    return [r[0] for r in rows]


def who_saved(user_ids, tmdb_id, kind):
    if not user_ids:
        return set()
    return {r[0] for r in _query(f"SELECT user_id FROM watchlist WHERE tmdb_id = ? AND type = ? AND user_id IN ({', '.join('?' * len(user_ids))});",
                                 (tmdb_id, kind, *user_ids), fetch=True)}
