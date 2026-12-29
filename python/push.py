"""Web push: notifications sent straight to a person's browser or phone."""
import base64
import json
import os
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from db import get_or_create_setting

# Endpoints come from the browser, so only ever post to real push services
PUSH_HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
KEY_PATTERN = re.compile(r"[A-Za-z0-9_\-=]{16,200}")


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _new_key():
    number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
    return _b64(number.to_bytes(32, "big"))


def _private_key():
    """Made once. Changing it would silently end everyone's subscription."""
    return get_or_create_setting("push_private_key", _new_key)


def public_key():
    raw = base64.urlsafe_b64decode(_private_key() + "=")
    key = ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    return _b64(key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))


def valid_endpoint(endpoint):
    if not isinstance(endpoint, str) or len(endpoint) > 1000:
        return False
    try:
        url = urlsplit(endpoint)
        host, port = url.hostname or "", url.port
    except ValueError:
        return False
    return (url.scheme == "https" and port in (None, 443) and "@" not in url.netloc
            and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS))


def valid_key(value):
    return isinstance(value, str) and KEY_PATTERN.fullmatch(value) is not None


def send(subscription, payload):
    """'sent', 'gone' if the device unsubscribed, or 'failed' if it's worth retrying."""
    try:
        webpush(
            {"endpoint": subscription["endpoint"],
             "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]}},
            json.dumps(payload),
            vapid_private_key=_private_key(),
            vapid_claims={"sub": os.getenv("RENDER_EXTERNAL_URL") or "https://example.com"},
            ttl=24 * 3600,
            headers={"Urgency": "high"},
            timeout=5,
        )
        return "sent"
    except WebPushException as e:
        status = e.response.status_code if e.response is not None else None
        if status in (404, 410):
            return "gone"
        print(f"[PUSH ERROR] Push service returned {status}")
    except Exception as e:
        print(f"[PUSH ERROR] Could not send: {type(e).__name__}")
    return "failed"
