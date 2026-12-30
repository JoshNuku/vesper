"""Every notification goes through deliver(): inbox first, then each device."""
import bot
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


def deliver(user_id, title, body, url="/", key=None, by=None):
    """False only if every device failed, so the caller can retry. Passing the
    same key again won't add a second inbox entry. by is the person who caused it."""
    if user_id == bot.UID:
        return True  # nobody reads its inbox
    if not get_user(user_id):
        return False
    add_notification(user_id, title, body, url, key, by)
    results = push_to_devices(user_id, {"title": title, "body": body, "url": url})
    return not results or any(results)
