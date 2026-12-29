"""Turns friends' saves, ratings and comments into a short feed."""


def group(events, limit=20):
    """Newest first. A run of saves by one person on one day becomes one entry."""
    entries = []
    for e in events:
        title = {"tmdb_id": e["tmdb_id"], "type": e["type"], "title": e["title"], "poster_path": e["poster_path"]}
        last = entries[-1] if entries else None
        if (last and e["kind"] == last["kind"] == "saved" and e["uid"] == last["user"]["uid"]
                and e["at"][:10] == last["at"][:10]):
            last["titles"].append(title)
            continue
        if len(entries) == limit:
            break
        entries.append({
            **{k: e[k] for k in ("kind", "id", "at", "score", "text", "likes", "liked", "replies")}, "titles": [title],
            "user": {"uid": e["uid"], "display_name": e["display_name"], "photo_url": e["photo_url"]},
        })
    return entries
