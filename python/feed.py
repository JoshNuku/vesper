"""Turns friends' saves, ratings and comments into a short feed."""
from datetime import timedelta

import bot

BOT_DAYS = 7
BUSY = 5


def quieten_bot(events, viewer, now):
    """Keep the bot's last week of posts, or only its newest when friends are busy."""
    since = f"{now - timedelta(days=BOT_DAYS):%Y-%m-%dT%H:%M}"
    friends = sum(e["uid"] not in (viewer, bot.UID) and e["at"] >= since for e in events)
    left = 1 if friends >= BUSY else BOT_DAYS
    kept = []
    for e in events:  # newest first
        if e["uid"] == bot.UID:
            if e["at"] < since or not left:
                continue
            left -= 1
        kept.append(e)
    return kept


def group(events, limit=20):
    """Newest first. A run of saves, or of titles watched, by one person on one day becomes one entry."""
    entries = []
    for e in events:
        title = {"tmdb_id": e["tmdb_id"], "type": e["type"], "title": e["title"], "poster_path": e["poster_path"]}
        last = entries[-1] if entries else None
        if (last and e["kind"] == last["kind"] and e["kind"] in ("saved", "watched") and e["uid"] == last["user"]["uid"]
                and e["at"][:10] == last["at"][:10]):
            last["titles"].append(title)
            continue
        if len(entries) == limit:
            break
        entries.append({
            **{k: e[k] for k in ("kind", "id", "at", "score", "text", "likes", "liked", "replies", "spoiler")}, "titles": [title],
            "user": {"uid": e["uid"], "display_name": e["display_name"], "photo_url": e["photo_url"], "bot": e["uid"] == bot.UID},
        })
    return entries
