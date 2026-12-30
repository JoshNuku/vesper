"""Usernames, passwords and staying signed in."""
import hashlib
import hmac
import re
import secrets
import threading
import time

import db

SESSION_SECONDS = 90 * 24 * 3600
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 5}  # OWASP's setting for 16 MB of memory

# Hashing is slow on purpose, so a rush of sign-ins must not use up the server
_hashing = threading.BoundedSemaphore(2)


class AuthError(Exception):
    """The caller has no valid sign-in."""


def valid_username(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_]{3,20}", value) is not None


def valid_password(value):
    return isinstance(value, str) and 8 <= len(value) <= 128


def _scrypt(password, salt):
    with _hashing:
        return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, **SCRYPT)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


def password_matches(password, saved):
    """False for accounts that never had a password."""
    salt, _, expected = (saved or "").partition("$")
    if not expected:
        return False
    return hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)).hex(), expected)


def new_recovery_code():
    """Sixteen letters and digits, without the ones that look alike."""
    letters = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(16))
    return "-".join(letters[i:i + 4] for i in range(0, 16, 4))


def recovery_hash(code):
    """The codes are too long to guess, so a plain hash is enough. None if it isn't one."""
    plain = re.sub(r"[\s-]", "", code).upper() if isinstance(code, str) else ""
    return hashlib.sha256(plain.encode()).hexdigest() if re.fullmatch(r"[A-Z2-9]{16}", plain) else None


class GuessLimit:
    """Allows a few tries per name, then none until the wait is over."""

    def __init__(self, tries=10, seconds=900, clock=time.monotonic):
        self._tries, self._seconds, self._clock = tries, seconds, clock
        self._seen = {}
        self._lock = threading.Lock()

    def allow(self, name):
        with self._lock:
            now = self._clock()
            if len(self._seen) > 10_000:
                self._seen = {k: v for k, v in self._seen.items() if v[1] > now}
            count, until = self._seen.get(name, (0, 0))
            if until <= now:
                count, until = 0, now + self._seconds
            self._seen[name] = (count + 1, until)
            return count < self._tries

    def clear(self, name):
        with self._lock:
            self._seen.pop(name, None)


def _token_hash(header):
    """Only a hash of each token is stored, so a leaked database signs nobody in."""
    scheme, _, token = (header or "").partition(" ")
    token = token.strip()
    if scheme != "Bearer" or not token:
        raise AuthError("Missing sign-in token.")
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def start_session(uid):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.add_session(_token_hash(f"Bearer {token}"), uid, now + SESSION_SECONDS, now)
    return token


def extend_session(header):
    db.extend_session(_token_hash(header), int(time.time()) + SESSION_SECONDS)


def end_session(header):
    db.delete_session(_token_hash(header))


def verify_token(header):
    """Return the signed-in user for an Authorization header, or raise AuthError."""
    uid = db.get_session_user(_token_hash(header), int(time.time()))
    if not uid:
        raise AuthError("Invalid sign-in token.")
    return {"uid": uid}
