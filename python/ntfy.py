"""Alerts for people who still use the ntfy app. New accounts use push.py."""
import base64
import re

import requests

NTFY_URL = "https://ntfy.sh"
TOPIC_PATTERN = re.compile(r"[-_A-Za-z0-9]{1,64}")


def valid_topic(topic):
    return bool(topic) and TOPIC_PATTERN.fullmatch(str(topic)) is not None


def _header(text):
    """HTTP headers can't carry emoji or accents, so ntfy accepts RFC 2047 encoding."""
    text = " ".join(str(text).split())
    if text.isascii():
        return text
    return f"=?UTF-8?B?{base64.b64encode(text.encode('utf-8')).decode('ascii')}?="


def send(topic, title, message, tags="clapper,popcorn", priority="urgent", click=None):
    """Return True only if ntfy accepted the notification."""
    if not valid_topic(topic):
        return False
    headers = {"Title": _header(title), "Priority": priority, "Tags": tags}
    if click:
        headers["Click"] = click
    try:
        response = requests.post(
            f"{NTFY_URL}/{topic}",
            data=message.encode("utf-8"),
            headers=headers,
            timeout=10,
        )
    except Exception as e:
        print(f"[NTFY ERROR] Could not send: {type(e).__name__}")
        return False
    if response.status_code != 200:
        print(f"[NTFY ERROR] ntfy returned HTTP {response.status_code}")
        return False
    return True
