import functools
import gzip
import hashlib
import html
import http.server
import json
import os
import random
import re
import secrets
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(BASE_DIR, 'web')

# Auto-load .env file if present, before importing modules that read settings
env_path = os.path.join(BASE_DIR, '.env')
if os.path.exists(env_path):
    with open(env_path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ.setdefault(k.strip(), v.strip())

import alerts  # noqa: E402
import bot  # noqa: E402
import feed  # noqa: E402
import push  # noqa: E402
import titles  # noqa: E402
import watching  # noqa: E402
import auth  # noqa: E402
from auth import AuthError, verify_token  # noqa: E402
from db import (  # noqa: E402
    init_db, get_db_status, load_watchlist, add_to_watchlist, remove_from_watchlist,
    get_user, create_user, get_login, get_password_hash, set_recovery, recover_account, update_user_settings, get_public_users,
    get_user_connections, manage_connection, are_connected, can_view_watchlist,
    add_rating, get_ratings, delete_rating,
    add_comment, get_comments, get_comment, delete_comment, get_user_activity,
    add_custom_reminder, update_custom_reminder, get_user_reminders, get_due_reminders,
    mark_reminder_sent, delete_custom_reminder, claim_alert, release_alert,
    save_subscription, delete_subscription, get_notifications, mark_notifications_read, get_events, get_post, set_like,
    get_requests, connection_state, is_blocked, has_blocked, set_block, get_blocked, befriend, get_invite_code, get_inviter, add_report, delete_account,
    get_open_reports, close_report, count_people, list_people,
)

PORT = int(os.getenv("PORT", 8000))
DEFAULT_TMDB_API_KEY = "802b2c4b88ea1183e50e6b285a27696e"
# The username of whoever reads reports and may delete anyone's post
ADMIN = os.getenv("ADMIN_USERNAME", "").strip()
REASONS = ('spam', 'abuse', 'spoiler', 'other')
MAX_BODY_BYTES = 1_000_000
PAGES = ('/about', '/terms', '/privacy')
AVATARS = ('popcorn', 'ghost', 'robot', 'alien', 'cat', 'vampire', 'astronaut', 'cyclops', 'mummy', 'ninja', 'pumpkin', 'skull')

DISCOVER_PATHS = {
    'popular_movies': ('movie/popular', 'movie'),
    'popular_tv': ('tv/popular', 'tv'),
    'upcoming': ('discover/movie', 'movie'),
    'now_playing': ('movie/now_playing', 'movie'),
}

_TMDB_CACHE = {}
TMDB_SECONDS = 3600
TMDB_KEEP = 100  # replies are up to about 100 KB each
_tmdb_replies = {}
# Keeps its connections open between questions
tmdb_session = requests.Session()
tmdb_session.mount('https://', requests.adapters.HTTPAdapter(pool_maxsize=16))
_release_check_lock = threading.Lock()
guesses = auth.GuessLimit()
bothers = auth.GuessLimit(tries=60, seconds=3600)  # things that send other people a notification


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def tmdb_get(path, **params):
    """Ask TMDB, or repeat its answer from the last hour."""
    key = (path, *sorted(params.items()))
    until, reply = _tmdb_replies.get(key, (0, None))
    if reply is None or until <= time.monotonic():
        params['api_key'] = os.getenv("TMDB_API_KEY") or DEFAULT_TMDB_API_KEY
        response = tmdb_session.get(f"https://api.themoviedb.org/3/{path}", params=params, timeout=10)
        response.raise_for_status()
        reply = response.content
        while len(_tmdb_replies) >= TMDB_KEEP:
            _tmdb_replies.pop(next(iter(_tmdb_replies), None), None)
        _tmdb_replies[key] = (time.monotonic() + TMDB_SECONDS, reply)
    return json.loads(reply)  # a fresh copy each time, as callers change it


LOGO_CARD = "/images/preview.png"  # what a chat shows for a link with no poster


def full_address(path):
    """Chats only fetch a preview picture by its whole address. Render says what ours is."""
    return os.getenv('RENDER_EXTERNAL_URL', '').rstrip('/') + path


@functools.lru_cache(maxsize=64)
def _packed(path, changed, size):
    """A text file as it is, zipped, and with a tag that changes when it does."""
    with open(path, 'rb') as f:
        raw = f.read()
    if path.endswith('sw.js'):
        raw = raw.replace(b'__VERSION__', app_version().encode())
    if path.endswith('.html'):
        raw = raw.replace(f'content="{LOGO_CARD}"'.encode(), f'content="{html.escape(full_address(LOGO_CARD))}"'.encode())
    return raw, gzip.compress(raw, 9), f'W/"{hashlib.sha256(raw).hexdigest()[:20]}"'


def app_version():
    """Changes whenever any of the app's own files do, so phones fetch the new ones."""
    names = sorted(e.path for e in os.scandir(WEB_DIR) if e.is_file())
    stamps = tuple((name, os.stat(name).st_mtime_ns, os.stat(name).st_size) for name in names)
    return _version_of(stamps)


@functools.lru_cache(maxsize=2)
def _version_of(stamps):
    digest = hashlib.sha256()
    for name, _, _ in stamps:
        with open(name, 'rb') as f:
            digest.update(f.read())
    return digest.hexdigest()[:12]


def get_media_brief(tmdb_id, media_type=None):
    """Title and poster. Posts from before we recorded the type try film, then show."""
    for kind in [media_type] if media_type in ('movie', 'tv') else ['movie', 'tv']:
        key = (kind, int(tmdb_id))
        if key not in _TMDB_CACHE:
            try:
                data = tmdb_get(f"{kind}/{key[1]}")
            except Exception:
                continue
            _TMDB_CACHE[key] = {"title": data.get('title') or data.get('name') or "Untitled",
                                "poster_path": data.get('poster_path'), "type": kind}
        return dict(_TMDB_CACHE[key])
    return {"title": "Untitled", "poster_path": None, "type": media_type or 'movie'}


def display_name(user, fallback="Someone"):
    return (user or {}).get('display_name') or fallback


def require(value, message):
    if value is None or value == '':
        raise HttpError(400, message)
    return value


def require_id(value, name):
    if not re.fullmatch(r"\d{1,12}", str(value if value is not None else '')):
        raise HttpError(400, f"Missing or invalid {name}.")
    return int(value)


def optional_media_type(value):
    return value if value in ('movie', 'tv') else None


def optional_country(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Z]{2}", value) else None


def require_title(value):
    """A film or show sent by the app, with an id and type we can trust."""
    if not isinstance(value, dict):
        raise HttpError(400, "Missing item.")
    return {**value, 'tmdb_id': require_id(value.get('tmdb_id'), 'tmdb_id'), 'type': require_media_type(value.get('type'))}


def admin_uid():
    return get_login(ADMIN)[0] if ADMIN else None


def account(user):
    """Someone's own account, as the app shows it to them."""
    return user and {**user, "is_admin": user['uid'] == admin_uid()}


def avatar_url(name):
    if not isinstance(name, str) or name not in AVATARS:
        raise HttpError(400, "Choose one of the avatars.")
    return f"/images/avatars/{name}.svg"


def require_media_type(value):
    if value not in ('movie', 'tv'):
        raise HttpError(400, "Type must be movie or tv.")
    return value


class CustomHandler(http.server.SimpleHTTPRequestHandler):
    # Some Windows machines map these wrongly, and then the app can't install
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        '.js': 'text/javascript',
        '.webmanifest': 'application/manifest+json',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def end_headers(self):
        # Replies about people are never kept. Files are, but checked for changes each time.
        is_api = getattr(self, 'path', '').startswith('/api/')  # a garbled request has no path
        self.send_header('Cache-Control', 'no-store' if is_api else 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        super().end_headers()

    def translate_path(self, path):
        page = urllib.parse.urlparse(path).path
        return super().translate_path(f"{page}.html" if page in PAGES else path)

    def _json(self, status_code, data):
        payload = json.dumps(data, default=str).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        # Sign-in replies come from POST and are left alone, as zipping secrets can give them away
        if self.command == 'GET' and len(payload) > 1000 and self._accepts_gzip():
            payload = gzip.compress(payload, 5)
            self.send_header('Content-Encoding', 'gzip')
            self.send_header('Vary', 'Accept-Encoding')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _accepts_gzip(self):
        return 'gzip' in self.headers.get('Accept-Encoding', '')

    def _shared_page(self):
        """The app, with a name and picture for the chat it was shared in. None for other addresses."""
        found = re.fullmatch(r"/t/(movie|tv)-(\d{1,12})|/join/([\w-]{1,32})", urllib.parse.urlparse(self.path).path)
        if not found:
            return None
        title, about, image = "Vesper", "Save it now. Hear when it's out.", full_address(LOGO_CARD)
        kind, tmdb_id, code = found.groups()
        try:
            if code:
                inviter = get_inviter(code)
                if inviter:
                    title = f"{display_name(inviter)} invited you to Vesper"
            else:
                item = tmdb_get(f"{kind}/{tmdb_id}")
                year = (item.get('release_date') or item.get('first_air_date') or '')[:4]
                title = (item.get('title') or item.get('name') or title) + (f" ({year})" if year else "")
                about = (item.get('overview') or about)[:200]
                if item.get('poster_path'):
                    image = f"https://image.tmdb.org/t/p/w500{item['poster_path']}"
        except Exception as e:
            print(f"[PREVIEW] {type(e).__name__}")
        tags = {"og:site_name": "Vesper", "og:type": "website", "og:title": title, "og:description": about, "og:image": image}
        card = "summary_large_image" if image == full_address(LOGO_CARD) else "summary"
        head = "".join(f'<meta property="{name}" content="{html.escape(value)}">\n  ' for name, value in tags.items())
        head += f'<meta name="twitter:card" content="{card}">\n  '
        with open(os.path.join(WEB_DIR, 'index.html'), encoding='utf-8', newline='') as f:
            page = f.read()
        return re.sub(r'<meta property="og:.*?</title>', lambda _: f"{head}<title>{html.escape(title)}</title>", page, count=1, flags=re.S).encode()

    def _send_shared(self, page):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Vary', 'Accept-Encoding')
        if self._accepts_gzip():
            page = gzip.compress(page, 5)
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(page)))
        self.end_headers()
        self.wfile.write(page)
        return True

    def _text_file(self):
        """Send one of the app's text files, zipped, or just say it hasn't changed. False if it isn't one."""
        shared = self._shared_page()
        if shared:
            return self._send_shared(shared)
        path = self.translate_path(self.path)
        if os.path.isdir(path):
            path = os.path.join(path, 'index.html')
        if not path.endswith(('.html', '.css', '.js', '.svg', '.webmanifest')) or not os.path.isfile(path):
            return False
        info = os.stat(path)
        is_worker = path.endswith('sw.js')
        raw, zipped, tag = _packed(path, app_version() if is_worker else info.st_mtime_ns, info.st_size)
        same = self.headers.get('If-None-Match') == tag
        self.send_response(304 if same else 200)
        self.send_header('ETag', tag)
        self.send_header('Vary', 'Accept-Encoding')
        if not same:
            body = zipped if self._accepts_gzip() else raw
            self.send_header('Content-Type', self.guess_type(path))
            if body is zipped:
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if not same:
            self.wfile.write(body)
        return True

    def _user(self):
        """The caller, taken only from their verified sign-in token."""
        return verify_token(self.headers.get('Authorization'))

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            raise HttpError(413, "Request is too large.")
        try:
            return json.loads(self.rfile.read(length).decode('utf-8')) if length > 0 else {}
        except ValueError:
            raise HttpError(400, "Body must be JSON.")

    def _handle(self, routes):
        parsed = urllib.parse.urlparse(self.path)
        params = {k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()}
        route = routes.get(parsed.path)
        try:
            # Read the body even when refusing, so the client gets our reply
            body = self._body() if self.command == 'POST' else {}
            if not route:
                raise HttpError(404, "Endpoint not found.")
            handler, is_public = route
            me = None if is_public else self._user()
            if not isinstance(body, dict):
                raise HttpError(400, "Body must be a JSON object.")
            result = handler(self, me, params if self.command != 'POST' else body)
            self._json(200, result)
        except AuthError:
            self._json(401, {"error": "Please sign in."})
        except HttpError as e:
            self._json(e.status, {"error": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            # Details can hold keys or SQL, so they stay out of the reply
            print(f"[ERROR] {self.command} {parsed.path}: {type(e).__name__}")
            self._json(500, {"error": "Something went wrong. Please try again."})

    def do_GET(self):
        if urllib.parse.urlparse(self.path).path.startswith('/api/'):
            self._handle(GET_ROUTES)
        elif not self._text_file():
            super().do_GET()

    def do_POST(self):
        self._handle(POST_ROUTES)

    def do_DELETE(self):
        self._handle(DELETE_ROUTES)

    # --- Titles (no sign-in needed) ---

    def _tmdb(self, path, **params):
        try:
            return tmdb_get(path, **params)
        except Exception as e:
            print(f"[TMDB ERROR] {path}: {type(e).__name__}")
            raise HttpError(502, "The movie database isn't responding. Please try again.")

    def discover(self, me, q):
        path, media_type = DISCOVER_PATHS.get(q.get('category'), ('trending/all/week', None))
        params = {}
        if q.get('category') == 'upcoming':
            # TMDB's own "upcoming" list is mostly films that are already out
            today = datetime.now(timezone.utc).date()
            params = {'primary_release_date.gte': str(today), 'primary_release_date.lte': str(today + timedelta(days=120)),
                      'sort_by': 'popularity.desc'}
        data = self._tmdb(path, **params)
        if media_type:
            for item in data.get('results', []):
                item.setdefault('media_type', media_type)
        return data

    def search(self, me, q):
        return self._tmdb('search/multi', query=require(q.get('query'), "Missing search query."))

    def details(self, me, q):
        media_type, media_id = require_media_type(q.get('type', 'movie')), require_id(q.get('id'), 'id')
        return self._tmdb(f"{media_type}/{media_id}", append_to_response="credits,release_dates,watch/providers")

    def recommendations(self, me, q):
        media_type, media_id = require_media_type(q.get('type', 'movie')), require_id(q.get('id'), 'id')
        return self._tmdb(f"{media_type}/{media_id}/recommendations")

    # --- Service checks ---

    def db_status(self, me, q):
        status = get_db_status()
        if not status.get('connected'):
            raise HttpError(503, "Database is unavailable.")
        return {"connected": True, "engine": status["engine"]}

    def cron(self, me, q):
        # Safe to leave open: alerts are only ever sent once, and checks don't overlap
        reminders_sent = process_pending_reminders()
        run_release_check()
        return {"status": "success", "reminders_sent": reminders_sent}

    # --- Account ---

    def sign_up(self, me, body):
        username, password = str(body.get('username') or '').strip(), body.get('password')
        if not auth.valid_username(username):
            raise HttpError(400, "Usernames are 3 to 20 letters, numbers or _.")
        if not auth.valid_password(password):
            raise HttpError(400, "Passwords need at least 8 characters.")
        photo = avatar_url(body.get('avatar'))
        if username.lower() == bot.NAME.lower() or get_login(username)[0]:
            raise HttpError(409, "That username is taken.")
        user = create_user(f"u_{secrets.token_hex(12)}", username, auth.hash_password(password), photo,
                           optional_country(body.get('country')))
        if not user:
            raise HttpError(409, "That username is taken.")
        inviter = get_inviter(body.get('invite')) if isinstance(body.get('invite'), str) else None
        if inviter:
            self._join(inviter, user, "Joined with your link. You're friends now")
        return self._signed_in(user['uid'], self._new_code(user['uid']))

    @staticmethod
    def _join(inviter, user, words):
        befriend(user['uid'], inviter['uid'])
        alerts.deliver(inviter['uid'], display_name(user), words, url=f"/?person={user['uid']}", by=user['uid'])

    def invite(self, me, q):
        return {"code": get_invite_code(me['uid'], lambda: secrets.token_urlsafe(9))}

    def invite_from(self, me, q):
        inviter = get_inviter(q.get('code'))
        if not inviter:
            raise HttpError(404, "That link doesn't work any more.")
        return {k: inviter[k] for k in ('display_name', 'photo_url')}

    def accept_invite(self, me, body):
        inviter = get_inviter(str(body.get('code') or ''))
        if not inviter or is_blocked(me['uid'], inviter['uid']):
            raise HttpError(404, "That link doesn't work any more.")
        if inviter['uid'] == me['uid']:
            raise HttpError(400, "That's your own link.")
        if not are_connected(me['uid'], inviter['uid']):
            self._join(inviter, get_user(me['uid']), "Used your link. You're friends now")
        return {"status": "success", "uid": inviter['uid']}

    def leave(self, me, body):
        self._check_password(me, body, "leave")
        if me['uid'] == admin_uid():  # or anyone could sign up with the name and take over
            raise HttpError(400, "You look after Vesper. Change ADMIN_USERNAME on the server first.")
        delete_account(me['uid'])
        return {"status": "success"}

    def _new_code(self, uid):
        code = auth.new_recovery_code()
        set_recovery(uid, auth.recovery_hash(code))
        return code

    def _signed_in(self, uid, code=None):
        reply = {"token": auth.start_session(uid), "user": account(get_user(uid))}
        return {**reply, "recovery_code": code} if code else reply

    def recover(self, me, body):
        username, password = str(body.get('username') or '').strip(), body.get('password')
        old = auth.recovery_hash(body.get('code'))
        if not auth.valid_password(password):
            raise HttpError(400, "Passwords need at least 8 characters.")
        wrong = HttpError(403, "That username and recovery code don't match.")
        if not auth.valid_username(username):
            raise wrong
        tries = f"recover {username.lower()}"
        if not guesses.allow(tries):
            raise HttpError(429, "Too many tries. Wait 15 minutes, then try again.")
        if not old:
            raise wrong
        code = auth.new_recovery_code()
        uid = recover_account(username, old, auth.hash_password(password), auth.recovery_hash(code))
        if not uid:
            raise wrong
        guesses.clear(tries)
        guesses.clear(username.lower())
        return self._signed_in(uid, code)

    def recovery_code(self, me, body):
        self._check_password(me, body, "code")
        return {"recovery_code": self._new_code(me['uid'])}

    @staticmethod
    def _check_password(me, body, why):
        tries = f"{why} {me['uid']}"
        if not guesses.allow(tries):
            raise HttpError(429, "Too many tries. Wait 15 minutes, then try again.")
        password = body.get('password')
        if not auth.valid_password(password) or not auth.password_matches(password, get_password_hash(me['uid'])):
            raise HttpError(403, "That password isn't right.")
        guesses.clear(tries)

    def log_in(self, me, body):
        username, password = str(body.get('username') or '').strip(), body.get('password')
        wrong = HttpError(403, "That username and password don't match.")
        if not auth.valid_username(username) or not auth.valid_password(password):
            raise wrong
        if not guesses.allow(username.lower()):
            raise HttpError(429, "Too many tries. Wait 15 minutes, then try again.")
        uid, saved = get_login(username)
        if not auth.password_matches(password, saved):
            raise wrong
        guesses.clear(username.lower())
        return self._signed_in(uid)

    def log_out(self, me, body):
        auth.end_session(self.headers.get('Authorization'))
        return {"status": "success"}

    def sync_user(self, me, body):
        auth.extend_session(self.headers.get('Authorization'))
        user = get_user(me['uid'])
        if not user:
            raise HttpError(500, "Could not load your account.")
        guess = optional_country(body.get('country'))
        if guess and not user['country']:
            user = update_user_settings(me['uid'], country=guess) or user
        return account(user)

    def profile(self, me, q):
        user = get_user(me['uid'])
        if not user:
            raise HttpError(404, "User not found.")
        return user

    def settings(self, me, body):
        photo = avatar_url(body['avatar']) if 'avatar' in body else None
        user = update_user_settings(me['uid'], photo_url=photo, is_public=body.get('is_public'), onboarded=body.get('onboarded'),
                                    country=optional_country(body.get('country')),
                                    mute_bot=bool(body['mute_bot']) if 'mute_bot' in body else None)
        if not user:
            raise HttpError(404, "User not found.")
        return account(user)

    # --- Notifications ---

    def inbox(self, me, q):
        return get_notifications(me['uid'])

    def read_inbox(self, me, body):
        mark_notifications_read(me['uid'], require_id(body.get('up_to'), 'up_to'))
        return {"status": "success"}

    def push_key(self, me, q):
        return {"key": push.public_key()}

    def subscribe(self, me, body):
        endpoint, keys = body.get('endpoint'), body.get('keys')
        if not push.valid_endpoint(endpoint) or not isinstance(keys, dict) \
                or not push.valid_key(keys.get('p256dh')) or not push.valid_key(keys.get('auth')):
            raise HttpError(400, "This browser's notification service isn't supported.")
        save_subscription(me['uid'], endpoint, keys['p256dh'], keys['auth'])
        return {"status": "success"}

    def unsubscribe(self, me, body):
        delete_subscription(str(require(body.get('endpoint'), "Missing endpoint.")), me['uid'])
        return {"status": "success"}

    def test_push(self, me, body):
        sent = alerts.push_to_devices(me['uid'], {
            "title": "Notifications are on", "body": "This is what a Vesper alert looks like.", "url": "/"})
        if not any(sent):
            raise HttpError(502, "Couldn't reach this device. Turn notifications off and on again.")
        return {"status": "success"}

    # --- Watchlist ---

    def watchlist(self, me, q):
        owner = q.get('user_id') or me['uid']
        if not can_view_watchlist(me['uid'], owner):
            raise HttpError(403, "This watchlist is private.")
        return load_watchlist(owner)

    def upcoming(self, me, q):
        return titles.upcoming(load_watchlist(me['uid']), tmdb_get, datetime.now(timezone.utc).date(),
                               (get_user(me['uid']) or {}).get('country'))

    def for_you(self, me, q):
        scores = {r['tmdb_id']: r['score'] or titles.UNRATED_SCORE for r in get_ratings(user_id=me['uid'])}
        try:
            return titles.recommend(load_watchlist(me['uid']) + watching.load_watched(me['uid']), scores, tmdb_get)
        except titles.Unavailable:
            raise HttpError(502, "The movie database isn't responding. Please try again.")

    def add_title(self, me, body):
        item = body.get('item')
        if not isinstance(item, dict):
            raise HttpError(400, "Missing item.")
        require_id(item.get('tmdb_id'), 'tmdb_id')
        if not add_to_watchlist(item, user_id=me['uid']):
            raise HttpError(500, "Could not add this title.")

        owner_id = body.get('copied_from_uid')
        if owner_id and owner_id != me['uid'] and can_view_watchlist(me['uid'], owner_id):
            media_type = 'tv' if item.get('type') == 'tv' else 'movie'
            alerts.deliver(owner_id, display_name(get_user(me['uid'])),
                           f"Saved {item.get('title') or 'a title'} from your watchlist",
                           url=alerts.title_path(media_type, int(item['tmdb_id'])), by=me['uid'])
        return {"status": "success"}

    def remove_title(self, me, q):
        if not remove_from_watchlist(require_id(q.get('tmdb_id'), 'tmdb_id'), user_id=me['uid']):
            raise HttpError(500, "Could not remove this title.")
        return {"status": "success"}

    # --- Watched, and episodes ---

    def watched(self, me, q):
        return watching.load_watched(me['uid'])

    def set_watched(self, me, body):
        item = require_title(body.get('item'))
        if body.get('on'):
            was_saved = watching.mark_watched(me['uid'], item, keep=bool(body.get('keep')))
            if item['type'] == 'tv':
                self._tick_everything(me['uid'], item['tmdb_id'])
            return {"status": "success", "was_saved": was_saved}
        watching.unmark_watched(me['uid'], item['tmdb_id'], item['type'])
        return {"status": "success"}

    @staticmethod
    def _tick_everything(uid, tmdb_id):
        """All the episodes shown so far, so the next one to come is the next to watch."""
        try:
            shown = titles.aired(tmdb_get(f"tv/{tmdb_id}"))
        except Exception as e:
            print(f"[EPISODES] {type(e).__name__}")
            return
        for season in {s for s, _ in shown}:
            watching.set_episodes(uid, tmdb_id, season, [n for s, n in shown if s == season], True)

    def season(self, me, q):
        return self._tmdb(f"tv/{require_id(q.get('id'), 'id')}/season/{require_id(q.get('season'), 'season')}")

    def episodes(self, me, q):
        return watching.episodes(me['uid'], require_id(q.get('tmdb_id'), 'tmdb_id'))

    def set_episodes(self, me, body):
        numbers = body.get('episodes')
        if not isinstance(numbers, list) or not 0 < len(numbers) <= 2000 or not all(type(n) is int and 0 <= n < 10_000 for n in numbers):
            raise HttpError(400, "Missing or invalid episodes.")
        watching.set_episodes(me['uid'], require_id(body.get('tmdb_id'), 'tmdb_id'), require_id(body.get('season'), 'season'), numbers, bool(body.get('on')))
        return {"status": "success"}

    def keep_watching(self, me, q):
        found = []
        started = watching.shows_started(me['uid'])
        shows = titles.try_each(lambda item: tmdb_get(f"tv/{item['tmdb_id']}"), [{"type": "tv", "tmdb_id": i} for i in started])
        for tmdb_id, show in zip(started, shows):
            if not show:
                continue
            following = titles.next_episode(show, watching.episodes(me['uid'], tmdb_id))
            if following:
                found.append({"tmdb_id": tmdb_id, "type": "tv", "title": show.get('name') or "Untitled", "poster_path": show.get('poster_path'),
                              "season": following[0], "episode": following[1]})
        return found

    # --- Watching together ---

    def together(self, me, q):
        tmdb_id, kind = require_id(q.get('tmdb_id'), 'tmdb_id'), require_media_type(q.get('type'))
        friends = get_user_connections(me['uid'])
        saved = watching.who_saved([f['uid'] for f in friends], tmdb_id, kind)
        plans = watching.plans(me['uid'], tmdb_id, kind)
        found = [{**f, "saved": f['uid'] in saved, "plan": plans.get(f['uid'])} for f in friends]
        return sorted(found, key=lambda f: (f['plan'] is None, not f['saved']))

    def plan_together(self, me, body):
        item, friend, action = require_title(body.get('item')), str(body.get('uid') or ''), body.get('action')
        title, about = str(item.get('title') or 'something')[:200], (item['tmdb_id'], item['type'])
        if action not in ('ask', 'yes', 'no'):
            raise HttpError(400, "Unknown action.")
        if not are_connected(me['uid'], friend):
            raise HttpError(403, "You can only ask friends.")
        words = None
        if action == 'no':
            watching.drop_plan(me['uid'], friend, *about)
        elif action == 'yes' or watching.plans(me['uid'], *about).get(friend) == 'received':
            if not watching.agree(me['uid'], friend, *about):
                raise HttpError(404, "They didn't ask, or changed their mind.")
            words = f"Is in for {title}"
            for uid in (me['uid'], friend):  # saved, so both hear when it's out
                if not any(i['tmdb_id'] == item['tmdb_id'] for i in load_watchlist(uid)):
                    add_to_watchlist({k: item.get(k) for k in watching.FIELDS}, user_id=uid)
        else:
            self._may_bother(me)
            watching.ask(me['uid'], friend, *about)
            words = f"Wants to watch {title} with you"
        if words and claim_alert(friend, f"plan:{action}:{about[1]}-{about[0]}:{me['uid']}"):
            alerts.deliver(friend, display_name(get_user(me['uid'])), words, url=alerts.title_path(about[1], about[0]), by=me['uid'])
        return {"status": "success"}

    def pick(self, me, q):
        """Something out already that neither has watched. What both saved comes first."""
        friend = q.get('uid') or ''
        if not are_connected(me['uid'], friend):
            raise HttpError(403, "You can only do this with friends.")
        key = lambda i: (i['type'], i['tmdb_id'])
        seen = {key(i) for uid in (me['uid'], friend) for i in watching.load_watched(uid)}
        lists = [[i for i in load_watchlist(uid) if key(i) not in seen] for uid in (me['uid'], friend)]
        mine, theirs = ({key(i): i for i, out in zip(items, titles.try_each(self._is_out, items)) if out} for items in lists)
        both = [{**mine[k], "from": "both"} for k in mine.keys() & theirs.keys()]
        rest = [{**i, "from": "me"} for k, i in mine.items() if k not in theirs] + [{**i, "from": "them"} for k, i in theirs.items() if k not in mine]
        random.shuffle(both)
        random.shuffle(rest)
        return (both + rest)[:20]

    @staticmethod
    def _is_out(item):
        year, now = str(item.get('release_year') or ''), datetime.now(timezone.utc)
        if not year or year > str(now.year):
            return False
        if year < str(now.year):
            return True
        details = tmdb_get(f"{item['type']}/{item['tmdb_id']}")
        return '' < (details.get('release_date') or details.get('first_air_date') or '') <= str(now.date())

    # --- Friends ---

    @staticmethod
    def _may_bother(me):
        if not bothers.allow(me['uid']):
            raise HttpError(429, "That's a lot in one go. Try again in an hour.")

    def requests(self, me, q):
        return get_requests(me['uid'])

    def blocks(self, me, q):
        return get_blocked(me['uid'])

    def block(self, me, body):
        other = require(body.get('uid'), "Missing uid.")
        if other in (me['uid'], bot.UID) or not get_user(other):
            raise HttpError(400, "This person can't be blocked.")
        set_block(me['uid'], other, bool(body.get('on')))
        return {"status": "success"}

    def report(self, me, body):
        reason, kind = body.get('reason'), body.get('kind')
        if reason not in REASONS or (kind not in ('rated', 'commented') if kind else not body.get('uid')):
            raise HttpError(400, "Missing or invalid report.")
        if kind:
            post = get_post(kind, require_id(body.get('id'), 'id'))
            if not post:
                raise HttpError(404, "That post is gone.")
            about, reported, words = f"{kind}:{int(body['id'])}", post['user_id'], post['text'] or ''
        else:
            about, reported, words = f"person:{body['uid']}", str(body['uid']), ''
        person = get_user(reported)
        if not person:
            raise HttpError(404, "User not found.")
        self._may_bother(me)
        if add_report(me['uid'], about, reported, reason, words) and admin_uid():
            said = f': "{words[:120]}"' if words else ''
            alerts.deliver(admin_uid(), f"Report: {reason}", f"{display_name(person)}{said}", url="/?tab=admin")
        return {"status": "success"}

    # --- Looking after Vesper: only for ADMIN ---

    @staticmethod
    def _only_admin(me):
        if me['uid'] != admin_uid():
            raise HttpError(403, "This page isn't for you.")

    def admin(self, me, q):
        self._only_admin(me)
        reports = get_open_reports()
        for report in reports:
            kind, _, which = report['about'].partition(':')
            post = get_post(kind, int(which)) if kind != 'person' else None
            report['gone'] = kind != 'person' and not post
            report['url'] = (f"/?person={urllib.parse.quote(which)}" if kind == 'person' else None if not post
                             else alerts.title_path(post['type'] or get_media_brief(post['tmdb_id'])['type'], post['tmdb_id']))
        return {"counts": count_people(bot.UID), "reports": reports}

    def admin_people(self, me, q):
        self._only_admin(me)
        return list_people(bot.UID, q.get('query') or '')

    def admin_report(self, me, body):
        self._only_admin(me)
        about, action = str(body.get('about') or ''), body.get('action')
        found = re.fullmatch(r"(person|rated|commented):(.+)", about)
        if not found or action not in ('ignore', 'delete') or (action == 'delete' and found[1] == 'person'):
            raise HttpError(400, "Unknown action.")
        if action == 'delete':
            post_id = require_id(found[2], 'about')
            (delete_rating if found[1] == 'rated' else delete_comment)(post_id, self._owner(me, found[1], post_id))
        close_report(about)
        return {"status": "success"}

    def admin_close(self, me, body):
        self._only_admin(me)
        uid = require(body.get('uid'), "Missing uid.")
        if uid in (me['uid'], bot.UID):
            raise HttpError(400, "This account can't be closed.")
        if not get_user(uid):
            raise HttpError(404, "User not found.")
        delete_account(uid)
        return {"status": "success"}

    def find_users(self, me, q):
        return get_public_users(current_uid=me['uid'], query=q.get('query'))

    def connections(self, me, q):
        return get_user_connections(me['uid'])

    def change_connection(self, me, body):
        other = require(body.get('receiver_id'), "Missing receiver_id.")
        action = body.get('action', 'request')
        if action not in ('request', 'accept', 'remove'):
            raise HttpError(400, "Unknown action.")
        if action != 'remove' and connection_state(me['uid'], other) not in ('friends', 'sent'):
            self._may_bother(me)
        before = connection_state(me['uid'], other)
        if not manage_connection(me['uid'], other, action):
            raise HttpError(*((404, "There's no request from this person.") if action == 'accept' else (403, "This person can't be added.")))
        after = connection_state(me['uid'], other)
        if after != before and after:
            words, url = (("Accepted your friend request", f"/?person={me['uid']}") if after == 'friends'
                          else ("Wants to be your friend", "/?tab=friends"))
            # Asking, cancelling and asking again tells them only once a day
            if claim_alert(other, f"{after}:{me['uid']}:{datetime.now(timezone.utc).date()}"):
                alerts.deliver(other, display_name(get_user(me['uid'])), words, url=url, by=me['uid'])
        return {"status": "success", "state": after}

    # --- Ratings and comments ---

    def ratings(self, me, q):
        return get_ratings(tmdb_id=require_id(q.get('tmdb_id'), 'tmdb_id'), viewer=me['uid'])

    def add_rating(self, me, body):
        tmdb_id = require_id(body.get('tmdb_id'), 'tmdb_id')
        try:
            score = float(body.get('score'))
        except (TypeError, ValueError):
            raise HttpError(400, "Missing score.")
        if not 0 < score <= 5:
            raise HttpError(400, "Score must be between 1 and 5.")
        if not add_rating(me['uid'], tmdb_id, body['score'], str(body.get('review') or ''),
                          media_type=optional_media_type(body.get('media_type')), spoiler=bool(body.get('spoiler'))):
            raise HttpError(500, "Could not save your rating.")
        return {"status": "success"}

    def remove_rating(self, me, q):
        rating_id = require_id(q.get('rating_id'), 'rating_id')
        return {"status": "success" if delete_rating(rating_id, self._owner(me, 'rated', rating_id)) else "error"}

    @staticmethod
    def _owner(me, kind, post_id):
        """Whose post to delete: only your own, unless you look after Vesper."""
        post = get_post(kind, post_id) if me['uid'] == admin_uid() else None
        return post['user_id'] if post else me['uid']

    def comments(self, me, q):
        return get_comments(tmdb_id=require_id(q.get('tmdb_id'), 'tmdb_id'), viewer=me['uid'])

    def add_comment(self, me, body):
        tmdb_id = require_id(body.get('tmdb_id'), 'tmdb_id')
        content = str(require(body.get('content'), "Missing content."))
        target_id, parent_id = body.get('target_user_id'), body.get('parent_id')
        parent = get_comment(require_id(parent_id, 'parent_id')) if parent_id else None
        if parent_id and (not parent or is_blocked(me['uid'], parent['user_id'])):
            raise HttpError(404, "That post is gone.")
        if not add_comment(me['uid'], tmdb_id, content, target_user_id=target_id, parent_id=parent_id,
                           media_type=optional_media_type(body.get('media_type')), spoiler=bool(body.get('spoiler'))):
            raise HttpError(500, "Could not post your comment.")

        recipient = None
        if parent:
            if parent['user_id'] != me['uid']:
                recipient, verb = parent['user_id'], "Replied"
        elif target_id and target_id != me['uid'] and can_view_watchlist(me['uid'], target_id):
            recipient, verb = target_id, f"On {body.get('media_title') or 'a title'}"
        if recipient:
            media_type = optional_media_type(body.get('media_type')) or get_media_brief(tmdb_id)['type']
            alerts.deliver(recipient, display_name(get_user(me['uid'])), f"{verb}: \"{content[:80]}\"",
                           url=alerts.title_path(media_type, tmdb_id), by=me['uid'])
        return {"status": "success"}

    def remove_comment(self, me, q):
        comment_id = require_id(q.get('comment_id'), 'comment_id')
        return {"status": "success" if delete_comment(comment_id, self._owner(me, 'commented', comment_id)) else "error"}

    def profile_page(self, me, q):
        uid = q.get('uid') or me['uid']
        user = get_user(uid)
        blocked = has_blocked(me['uid'], uid)
        if not user or (is_blocked(me['uid'], uid) and not blocked):
            raise HttpError(404, "User not found.")
        page = {"user": {k: user[k] for k in ('uid', 'display_name', 'photo_url')},
                "is_me": uid == me['uid'], "is_friend": are_connected(me['uid'], uid)}
        if blocked:
            return {**page, "blocked": True, "state": None}
        page["state"] = connection_state(me['uid'], uid)
        if not can_view_watchlist(me['uid'], uid):
            return {**page, "private": True}
        return {
            **page, "joined": str(user['created_at'])[:10], "friends": len(get_user_connections(uid)),
            "posts": self._with_titles(feed.group(get_events(me['uid'], by=uid), limit=80)),
            "likes": self._with_titles(feed.group(get_events(me['uid'], liked_by=uid), limit=80)),
            "films": load_watchlist(uid), "watched": watching.load_watched(uid),
        }

    def friends_feed(self, me, q):
        muted = (get_user(me['uid']) or {}).get('mute_bot')
        events = get_events(me['uid'], also=None if muted else bot.UID)
        return self._with_titles(feed.group(feed.quieten_bot(events, me['uid'], datetime.now(timezone.utc))))

    def title_posts(self, me, q):
        title = require_id(q.get('tmdb_id'), 'tmdb_id'), require_media_type(q.get('type'))
        return feed.group(get_events(me['uid'], title), limit=80)

    def _with_titles(self, entries):
        for title in (t for entry in entries for t in entry['titles'] if not t['title']):
            title.update(get_media_brief(title['tmdb_id'], title['type']))
        return entries

    def like(self, me, body):
        kind, post_id = body.get('kind'), require_id(body.get('id'), 'id')
        if kind not in ('rated', 'commented'):
            raise HttpError(400, "Unknown kind of post.")
        post = get_post(kind, post_id)
        if not post or is_blocked(me['uid'], post['user_id']):
            raise HttpError(404, "That post is gone.")
        on = bool(body.get('on'))
        set_like(me['uid'], kind, post_id, on)
        # Liking, unliking and liking again tells them only once
        if on and post['user_id'] != me['uid'] and claim_alert(post['user_id'], f"like:{kind}:{post_id}:{me['uid']}"):
            brief = get_media_brief(post['tmdb_id'], post['type'])
            alerts.deliver(post['user_id'], display_name(get_user(me['uid'])), f"Liked your post about {brief['title']}",
                           url=alerts.title_path(brief['type'], post['tmdb_id']), by=me['uid'])
        return {"status": "success"}

    def activity(self, me, q):
        activity = get_user_activity(me['uid'])
        for entry in activity['ratings'] + activity['comments']:
            if not entry.get('title') or not entry.get('poster_path'):
                brief = get_media_brief(entry['tmdb_id'], entry.get('type'))
                for key in ('title', 'poster_path', 'type'):
                    entry[key] = entry.get(key) or brief[key]
        return activity

    # --- Reminders ---

    def reminders(self, me, q):
        return get_user_reminders(me['uid'])

    def add_reminder(self, me, body):
        tmdb_id = require_id(body.get('tmdb_id'), 'tmdb_id')
        title = require(body.get('media_title'), "Missing media_title.")
        try:
            reminder = add_custom_reminder(
                me['uid'], tmdb_id, title, require_media_type(body.get('media_type', 'movie')),
                body.get('poster_path', ''), require(body.get('remind_at'), "Missing remind_at."), body.get('note', ''))
        except ValueError:
            raise HttpError(400, "That date and time isn't valid.")
        if not reminder:
            raise HttpError(500, "Could not set your reminder.")
        return reminder

    def edit_reminder(self, me, body):
        reminder_id = require_id(body.get('reminder_id'), 'reminder_id')
        try:
            updated = update_custom_reminder(reminder_id, me['uid'], require(body.get('remind_at'), "Missing remind_at."),
                                             body.get('note', ''))
        except ValueError:
            raise HttpError(400, "That date and time isn't valid.")
        if not updated:
            raise HttpError(404, "Reminder not found.")
        return {"status": "success"}

    def remove_reminder(self, me, q):
        done = delete_custom_reminder(require_id(q.get('reminder_id'), 'reminder_id'), me['uid'])
        return {"status": "success" if done else "error"}


# path: (handler, open to people who aren't signed in)
GET_ROUTES = {
    '/api/discover': (CustomHandler.discover, True),
    '/api/search': (CustomHandler.search, True),
    '/api/details': (CustomHandler.details, True),
    '/api/recommendations': (CustomHandler.recommendations, True),
    '/api/db-status': (CustomHandler.db_status, True),
    '/api/cron/check': (CustomHandler.cron, True),
    '/api/cron/trigger': (CustomHandler.cron, True),
    '/api/user/profile': (CustomHandler.profile, False),
    '/api/user/activity': (CustomHandler.activity, False),
    '/api/users/search': (CustomHandler.find_users, False),
    '/api/connections': (CustomHandler.connections, False),
    '/api/watchlist': (CustomHandler.watchlist, False),
    '/api/profile': (CustomHandler.profile_page, False),
    '/api/requests': (CustomHandler.requests, False),
    '/api/admin': (CustomHandler.admin, False),
    '/api/admin/people': (CustomHandler.admin_people, False),
    '/api/blocks': (CustomHandler.blocks, False),
    '/api/invite': (CustomHandler.invite, False),
    '/api/invite/from': (CustomHandler.invite_from, True),
    '/api/watched': (CustomHandler.watched, False),
    '/api/season': (CustomHandler.season, True),
    '/api/episodes': (CustomHandler.episodes, False),
    '/api/keep-watching': (CustomHandler.keep_watching, False),
    '/api/together': (CustomHandler.together, False),
    '/api/pick': (CustomHandler.pick, False),
    '/api/feed': (CustomHandler.friends_feed, False),
    '/api/posts': (CustomHandler.title_posts, False),
    '/api/notifications': (CustomHandler.inbox, False),
    '/api/push/key': (CustomHandler.push_key, False),
    '/api/upcoming': (CustomHandler.upcoming, False),
    '/api/for-you': (CustomHandler.for_you, False),
    '/api/ratings': (CustomHandler.ratings, False),
    '/api/comments': (CustomHandler.comments, False),
    '/api/reminders': (CustomHandler.reminders, False),
}
POST_ROUTES = {
    '/api/signup': (CustomHandler.sign_up, True),
    '/api/login': (CustomHandler.log_in, True),
    '/api/recover': (CustomHandler.recover, True),
    '/api/recovery-code': (CustomHandler.recovery_code, False),
    '/api/logout': (CustomHandler.log_out, False),
    '/api/user/sync': (CustomHandler.sync_user, False),
    '/api/user/settings': (CustomHandler.settings, False),
    '/api/like': (CustomHandler.like, False),
    '/api/block': (CustomHandler.block, False),
    '/api/admin/report': (CustomHandler.admin_report, False),
    '/api/admin/close': (CustomHandler.admin_close, False),
    '/api/report': (CustomHandler.report, False),
    '/api/invite/accept': (CustomHandler.accept_invite, False),
    '/api/account/delete': (CustomHandler.leave, False),
    '/api/watched': (CustomHandler.set_watched, False),
    '/api/episodes': (CustomHandler.set_episodes, False),
    '/api/together': (CustomHandler.plan_together, False),
    '/api/notifications/read': (CustomHandler.read_inbox, False),
    '/api/push/subscribe': (CustomHandler.subscribe, False),
    '/api/push/unsubscribe': (CustomHandler.unsubscribe, False),
    '/api/push/test': (CustomHandler.test_push, False),
    '/api/watchlist': (CustomHandler.add_title, False),
    '/api/watchlist/remove': (CustomHandler.remove_title, False),
    '/api/connections': (CustomHandler.change_connection, False),
    '/api/ratings': (CustomHandler.add_rating, False),
    '/api/ratings/delete': (CustomHandler.remove_rating, False),
    '/api/comments': (CustomHandler.add_comment, False),
    '/api/comments/delete': (CustomHandler.remove_comment, False),
    '/api/reminders': (CustomHandler.add_reminder, False),
    '/api/reminders/update': (CustomHandler.edit_reminder, False),
    '/api/reminders/delete': (CustomHandler.remove_reminder, False),
}
DELETE_ROUTES = {
    '/api/watchlist': (CustomHandler.remove_title, False),
    '/api/ratings': (CustomHandler.remove_rating, False),
    '/api/comments': (CustomHandler.remove_comment, False),
    '/api/reminders': (CustomHandler.remove_reminder, False),
}


def process_pending_reminders():
    sent_count = 0
    for rem in get_due_reminders():
        # The key includes the time, so an edited reminder can go out again
        key = f"reminder:{rem['id']}:{rem['remind_at']}"
        try:
            if not claim_alert(rem['user_id'], key):
                continue
            delivered = alerts.deliver(
                rem['user_id'], f"Time to watch {rem['media_title']}", rem.get('note') or "You asked for a reminder.",
                url=alerts.title_path(rem['media_type'], rem['tmdb_id']), key=key)
            if delivered:
                mark_reminder_sent(rem['id'])
                sent_count += 1
            else:
                release_alert(rem['user_id'], key)
        except Exception as e:
            print(f"[REMINDER ERROR] {rem['id']}: {type(e).__name__}")
    return sent_count


def run_release_check():
    """Check releases, unless a check is already running."""
    if not _release_check_lock.acquire(blocking=False):
        return
    try:
        try:
            bot.post_daily(tmdb_get, datetime.now(timezone.utc))
        except Exception as e:
            print(f"[BOT] {type(e).__name__}")
        from checker import check_releases
        check_releases()
    finally:
        _release_check_lock.release()


def start_release_checker_daemon():
    def _checker_loop():
        time.sleep(3)
        while True:
            try:
                run_release_check()
            except Exception as e:
                print(f"[DAEMON ERROR] Release check: {type(e).__name__}")
            time.sleep(6 * 3600)

    def _reminders_loop():
        time.sleep(2)
        while True:
            try:
                process_pending_reminders()
            except Exception as e:
                print(f"[DAEMON ERROR] Reminders: {type(e).__name__}")
            time.sleep(20)

    threading.Thread(target=_checker_loop, daemon=True).start()
    threading.Thread(target=_reminders_loop, daemon=True).start()


def make_server(host, port):
    return http.server.ThreadingHTTPServer((host, port), CustomHandler)


if __name__ == "__main__":
    init_db()
    print(f"UI & Database Server running at: http://localhost:{PORT}")
    print("Press Ctrl+C to stop.")
    start_release_checker_daemon()
    make_server("", PORT).serve_forever()
