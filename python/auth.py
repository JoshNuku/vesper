"""Works out who is calling from their Firebase ID token."""
import os
import time

import google.auth.exceptions
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

DEFAULT_PROJECT_ID = "swivel-ec2db"

CERT_LIFETIME_SECONDS = 3600


class CachedCerts:
    """Keeps Google's signing keys between requests instead of downloading them each time."""

    def __init__(self, fetch, clock=time.monotonic):
        self._fetch = fetch
        self._clock = clock
        self._saved = {}

    def __call__(self, url, **kwargs):
        saved = self._saved.get(url)
        if saved and self._clock() < saved[0]:
            return saved[1]
        response = self._fetch(url, **kwargs)
        if response.status == 200:
            self._saved[url] = (self._clock() + CERT_LIFETIME_SECONDS, response)
        return response


_request = CachedCerts(google_requests.Request())


class AuthError(Exception):
    """The caller has no valid sign-in."""


def verify_token(header):
    """Return the signed-in user for an Authorization header, or raise AuthError."""
    scheme, _, token = (header or "").partition(" ")
    token = token.strip()
    if scheme != "Bearer" or not token:
        raise AuthError("Missing sign-in token.")

    project = os.getenv("FIREBASE_PROJECT_ID") or DEFAULT_PROJECT_ID
    try:
        claims = id_token.verify_firebase_token(token, _request, audience=project,
                                                clock_skew_in_seconds=10)
    except (ValueError, google.auth.exceptions.GoogleAuthError) as e:
        raise AuthError("Invalid sign-in token.") from e

    if not claims or claims.get("iss") != f"https://securetoken.google.com/{project}" or not claims.get("sub"):
        raise AuthError("Invalid sign-in token.")
    return {
        "uid": claims["sub"],
        "email": claims.get("email"),
        "name": claims.get("name"),
        "picture": claims.get("picture"),
    }
