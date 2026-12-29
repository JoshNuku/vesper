"""Every notification goes through deliver(): inbox first, then each device."""
import os

import ntfy
import push
from db import add_notification, delete_subscription, get_subscriptions, get_user


def title_path(media_type, tmdb_id):
    return f"/?title={media_type}-{tmdb_id}"


def push_to_devices(user_id, payload):
    results = []
    for subscription in get_subscriptions(user_id):
        result = push.send(subscription, payload)
        if result == "gone":
            delete_subscription(subscription["endpoint"], user_id)
        else:
            results.append(result == "sent")
    return results


def deliver(user_id, title, body, url="/", key=None, tags="clapper", urgent=False):
    """False only if every device failed, so the caller can retry. Passing the
    same key again won't add a second inbox entry."""
    user = get_user(user_id)
    if not user:
        return False
    add_notification(user_id, title, body, url, key)
    results = push_to_devices(user_id, {"title": title, "body": body, "url": url})
    if user.get("ntfy_topic"):
        site = os.getenv("RENDER_EXTERNAL_URL")
        results.append(ntfy.send(user["ntfy_topic"], title, body, tags=tags, priority="urgent" if urgent else "default",
                                 click=site.rstrip("/") + url if site else None))
    return not results or any(results)
