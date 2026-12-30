import os
import sqlite3
from datetime import datetime, timedelta, timezone

from pool import Pool

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "media_tracker.db")

def get_db_url():
    url = os.getenv("DATABASE_URL")
    if url and url.strip():
        return url.strip()
    return None

def get_masked_db_url():
    url = get_db_url()
    if not url:
        return f"SQLite ({DB_PATH})"
    try:
        # Mask user:password in postgres://user:pass@host/db
        parts = url.split('@')
        if len(parts) == 2:
            prefix = parts[0].split('//')[0] + "//***:***"
            return f"{prefix}@{parts[1]}"
    except Exception:
        pass
    return "PostgreSQL (Configured)"

def _connect(url):
    import psycopg2
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    # Connect to PostgreSQL (try direct, fallback to sslmode='require')
    try:
        if "sslmode=" not in url and ("render.com" in url or "dpg-" in url or "amazonaws.com" in url or "supabase" in url):
            return psycopg2.connect(url, sslmode='require', connect_timeout=10)
        return psycopg2.connect(url, connect_timeout=10)
    except Exception:
        try:
            return psycopg2.connect(url, sslmode='require', connect_timeout=10)
        except Exception as e:
            print(f"[VESPER DB FATAL] Failed to connect to PostgreSQL: {e}")
            raise

_pool = Pool(_connect)

def get_connection():
    db_url = get_db_url()
    if db_url:
        return _pool.get(db_url)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def _sql(query):
    """Queries are written with SQLite's ? placeholders; Postgres wants %s."""
    return query.replace("?", "%s") if get_db_url() else query

def to_utc(value):
    """Normalise an ISO time to 'YYYY-MM-DD HH:MM:SS' in UTC. No zone means UTC."""
    parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%d %H:%M:%S")

def utc_for_api(value):
    try:
        return to_utc(value).replace(" ", "T") + "Z"
    except ValueError:
        return str(value)

def clean_float(val):
    if val is None or val == "" or val == "N/A" or val == "null":
        return None
    try:
        f = float(val)
        return f if f == f else None  # Filter out NaN
    except (ValueError, TypeError):
        return None

def get_db_status():
    db_url = get_db_url()
    status = {
        "engine": "postgresql" if db_url else "sqlite",
        "database_url_configured": bool(db_url),
        "target": get_masked_db_url(),
        "connected": False,
        "users_count": 0,
        "watchlist_count": 0,
        "error": None
    }
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users;")
        u_row = cursor.fetchone()
        status["users_count"] = u_row[0] if u_row else 0
        
        cursor.execute("SELECT COUNT(*) FROM watchlist;")
        w_row = cursor.fetchone()
        status["watchlist_count"] = w_row[0] if w_row else 0
        
        status["connected"] = True
        conn.close()
    except Exception as e:
        status["error"] = str(e)
    return status

def init_db():
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        
        # 1. Users table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    uid VARCHAR(128) PRIMARY KEY,
                    email TEXT,
                    display_name TEXT,
                    photo_url TEXT,
                    is_public BOOLEAN DEFAULT TRUE,
                    onboarded BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    uid TEXT PRIMARY KEY,
                    email TEXT,
                    display_name TEXT,
                    photo_url TEXT,
                    is_public INTEGER DEFAULT 1,
                    onboarded INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

        # 2. Watchlist table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS watchlist (
                    user_id VARCHAR(128) DEFAULT 'default_user',
                    tmdb_id INT NOT NULL,
                    type VARCHAR(10) NOT NULL,
                    title TEXT NOT NULL,
                    poster_path TEXT,
                    vote_average NUMERIC,
                    release_year VARCHAR(10),
                    overview TEXT,
                    status VARCHAR(20) DEFAULT 'plan_to_watch',
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, tmdb_id)
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS watchlist (
                    user_id TEXT DEFAULT 'default_user',
                    tmdb_id INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    poster_path TEXT,
                    vote_average REAL,
                    release_year TEXT,
                    overview TEXT,
                    status TEXT DEFAULT 'plan_to_watch',
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (user_id, tmdb_id)
                );
            """)

        # Safe Column and Primary Key migrations for existing watchlist tables
        try:
            if db_url:
                cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'watchlist' AND column_name = 'user_id';")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE watchlist ADD COLUMN user_id VARCHAR(128) DEFAULT 'default_user';")
                
                cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'watchlist' AND column_name = 'status';")
                if not cursor.fetchone():
                    cursor.execute("ALTER TABLE watchlist ADD COLUMN status VARCHAR(20) DEFAULT 'plan_to_watch';")

                cursor.execute("UPDATE watchlist SET user_id = 'default_user' WHERE user_id IS NULL;")

                # Ensure primary key is composite (user_id, tmdb_id)
                try:
                    cursor.execute("""
                        SELECT c.conname, array_agg(a.attname::text)
                        FROM pg_constraint c
                        JOIN pg_class t ON c.conrelid = t.oid
                        JOIN pg_namespace n ON t.relnamespace = n.oid
                        JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                        WHERE t.relname = 'watchlist' AND c.contype = 'p'
                        GROUP BY c.conname;
                    """)
                    pk_info = cursor.fetchone()
                    if pk_info:
                        pk_name, pk_cols = pk_info[0], pk_info[1]
                        if set(pk_cols) != {'user_id', 'tmdb_id'}:
                            cursor.execute(f"ALTER TABLE watchlist DROP CONSTRAINT {pk_name} CASCADE;")
                            cursor.execute("ALTER TABLE watchlist ALTER COLUMN user_id SET NOT NULL;")
                            cursor.execute("ALTER TABLE watchlist ALTER COLUMN tmdb_id SET NOT NULL;")
                            cursor.execute("ALTER TABLE watchlist ADD PRIMARY KEY (user_id, tmdb_id);")
                    else:
                        cursor.execute("ALTER TABLE watchlist ALTER COLUMN user_id SET NOT NULL;")
                        cursor.execute("ALTER TABLE watchlist ALTER COLUMN tmdb_id SET NOT NULL;")
                        cursor.execute("ALTER TABLE watchlist ADD PRIMARY KEY (user_id, tmdb_id);")
                except Exception as e_pg_pk:
                    print("[DB NOTICE] Postgres primary key update:", e_pg_pk)

                try:
                    cursor.execute("ALTER TABLE watchlist DROP CONSTRAINT IF EXISTS watchlist_tmdb_id_key CASCADE;")
                except Exception:
                    pass
            else:
                cursor.execute("PRAGMA table_info(watchlist);")
                cols_info = cursor.fetchall()
                # cols_info: (cid, name, type, notnull, dflt_value, pk)
                col_names = [c[1] for c in cols_info]
                pk_cols = [c[1] for c in cols_info if c[5] > 0]
                
                # Check if user_id is missing or if primary key is not composite (user_id, tmdb_id)
                if 'user_id' not in col_names or set(pk_cols) != {'user_id', 'tmdb_id'}:
                    print("[DB MIGRATION] Migrating SQLite watchlist table to composite PRIMARY KEY (user_id, tmdb_id)...")
                    cursor.execute("""
                        CREATE TABLE watchlist_migration_temp (
                            user_id TEXT DEFAULT 'default_user',
                            tmdb_id INTEGER NOT NULL,
                            type TEXT NOT NULL,
                            title TEXT NOT NULL,
                            poster_path TEXT,
                            vote_average REAL,
                            release_year TEXT,
                            overview TEXT,
                            status TEXT DEFAULT 'plan_to_watch',
                            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                            PRIMARY KEY (user_id, tmdb_id)
                        );
                    """)
                    
                    has_uid = 'user_id' in col_names
                    has_status = 'status' in col_names
                    has_added_at = 'added_at' in col_names
                    
                    uid_expr = "COALESCE(user_id, 'default_user')" if has_uid else "'default_user'"
                    status_expr = "COALESCE(status, 'plan_to_watch')" if has_status else "'plan_to_watch'"
                    added_at_expr = "COALESCE(added_at, CURRENT_TIMESTAMP)" if has_added_at else "CURRENT_TIMESTAMP"
                    
                    cursor.execute(f"""
                        INSERT OR IGNORE INTO watchlist_migration_temp (user_id, tmdb_id, type, title, poster_path, vote_average, release_year, overview, status, added_at)
                        SELECT {uid_expr}, tmdb_id, type, title, poster_path, vote_average, release_year, overview, {status_expr}, {added_at_expr}
                        FROM watchlist;
                    """)
                    cursor.execute("DROP TABLE watchlist;")
                    cursor.execute("ALTER TABLE watchlist_migration_temp RENAME TO watchlist;")
                    print("[DB MIGRATION] SQLite watchlist table migration completed successfully.")
        except Exception as e:
            print("[DB NOTICE] Watchlist migration check:", e)

        # 3. Connections table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS connections (
                    requester_id VARCHAR(128) NOT NULL,
                    receiver_id VARCHAR(128) NOT NULL,
                    status VARCHAR(20) DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (requester_id, receiver_id)
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS connections (
                    requester_id TEXT NOT NULL,
                    receiver_id TEXT NOT NULL,
                    status TEXT DEFAULT 'pending',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (requester_id, receiver_id)
                );
            """)

        # 4. Ratings table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ratings (
                    id SERIAL PRIMARY KEY,
                    user_id VARCHAR(128) NOT NULL,
                    tmdb_id INT NOT NULL,
                    score NUMERIC NOT NULL,
                    review TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (user_id, tmdb_id)
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS ratings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    score REAL NOT NULL,
                    review TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (user_id, tmdb_id)
                );
            """)

        # 5. Comments table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS comments (
                    id SERIAL PRIMARY KEY,
                    user_id VARCHAR(128) NOT NULL,
                    tmdb_id INT NOT NULL,
                    target_user_id VARCHAR(128),
                    parent_id INT DEFAULT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS comments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    target_user_id TEXT,
                    parent_id INTEGER DEFAULT NULL,
                    content TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

        # 6. Custom Reminders table
        if db_url:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS custom_reminders (
                    id SERIAL PRIMARY KEY,
                    user_id VARCHAR(128) NOT NULL,
                    tmdb_id INT NOT NULL,
                    media_title TEXT NOT NULL,
                    media_type VARCHAR(20) DEFAULT 'movie',
                    poster_path TEXT DEFAULT '',
                    remind_at TIMESTAMP NOT NULL,
                    note TEXT DEFAULT '',
                    is_sent BOOLEAN DEFAULT FALSE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
        else:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS custom_reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    tmdb_id INTEGER NOT NULL,
                    media_title TEXT NOT NULL,
                    media_type TEXT DEFAULT 'movie',
                    poster_path TEXT DEFAULT '',
                    remind_at TEXT NOT NULL,
                    note TEXT DEFAULT '',
                    is_sent INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

        # 7. Alerts already sent, so overlapping checks cannot repeat them
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sent_alerts (
                user_id VARCHAR(128) NOT NULL,
                alert_key VARCHAR(255) NOT NULL,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, alert_key)
            );
        """)

        # Push subscriptions, one per device
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS push_subscriptions (
                endpoint VARCHAR(1000) PRIMARY KEY,
                user_id VARCHAR(128) NOT NULL,
                p256dh TEXT NOT NULL,
                auth TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)

        # The in-app inbox. alert_key stops a retried alert appearing twice.
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS notifications (
                id {"SERIAL PRIMARY KEY" if db_url else "INTEGER PRIMARY KEY AUTOINCREMENT"},
                user_id VARCHAR(128) NOT NULL,
                alert_key VARCHAR(255),
                title TEXT NOT NULL,
                body TEXT NOT NULL,
                url TEXT NOT NULL,
                is_read INTEGER DEFAULT 0,
                created_at TIMESTAMP NOT NULL,
                UNIQUE (user_id, alert_key)
            );
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS likes (
                user_id VARCHAR(128) NOT NULL,
                kind VARCHAR(16) NOT NULL,
                post_id INTEGER NOT NULL,
                PRIMARY KEY (kind, post_id, user_id)
            );
        """)

        # Values the app makes for itself, such as its push signing key
        cursor.execute("CREATE TABLE IF NOT EXISTS app_settings (name VARCHAR(64) PRIMARY KEY, value TEXT NOT NULL);")

        # 8. Safe Unique Index Migrations (ensures ON CONFLICT works even on upgraded schemas)
        try:
            cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS watchlist_user_tmdb_uq_idx ON watchlist (user_id, tmdb_id);")
            cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS ratings_user_tmdb_uq_idx ON ratings (user_id, tmdb_id);")
            conn.commit()
        except Exception as e:
            print("[DB NOTICE] Index setup notice:", e)

        conn.commit()

        # Films and shows can share a number, so posts record which one they're about.
        # A person's country decides which film dates they are told about.
        for table, column in (("ratings", "media_type VARCHAR(10)"), ("comments", "media_type VARCHAR(10)"),
                              ("users", "country VARCHAR(2)"),
                              # Empty for accounts made with Google, before usernames
                              ("users", "username_key VARCHAR(64)"), ("users", "password_hash TEXT"), ("users", "recovery_hash VARCHAR(64)"),
                              ("users", "mute_bot BOOLEAN DEFAULT FALSE"), ("users", "invite_code VARCHAR(32)"),
                              ("ratings", "spoiler BOOLEAN DEFAULT FALSE"), ("comments", "spoiler BOOLEAN DEFAULT FALSE"),
                              # Who caused it, so it can go when they leave
                              ("notifications", "from_id VARCHAR(128)"), ("reports", "handled BOOLEAN DEFAULT FALSE")):
            try:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column};")
                conn.commit()
            except Exception:
                conn.rollback()  # already there

        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_username_uq_idx ON users (username_key);")
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(128) NOT NULL,
                expires_at BIGINT NOT NULL
            );
        """)
        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_invite_uq_idx ON users (invite_code);")
        person, title = "VARCHAR(128) NOT NULL", "tmdb_id INTEGER NOT NULL, type VARCHAR(10) NOT NULL"
        for table, columns in (
                ("blocks", f"blocker_id {person}, blocked_id {person}, PRIMARY KEY (blocker_id, blocked_id)"),
                ("reports", f"reporter_id {person}, about VARCHAR(160) NOT NULL, reported_id {person}, reason VARCHAR(20) NOT NULL, "
                            "words TEXT, handled BOOLEAN DEFAULT FALSE, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (reporter_id, about)"),
                ("watched", f"user_id {person}, {title}, title TEXT NOT NULL, poster_path TEXT, vote_average NUMERIC, release_year VARCHAR(10), "
                            "watched_at TIMESTAMP NOT NULL, PRIMARY KEY (user_id, tmdb_id, type)"),
                ("episodes", f"user_id {person}, tmdb_id INTEGER NOT NULL, season INTEGER NOT NULL, episode INTEGER NOT NULL, "
                             "seen_at TIMESTAMP NOT NULL, PRIMARY KEY (user_id, tmdb_id, season, episode)"),
                ("plans", f"from_id {person}, to_id {person}, {title}, agreed BOOLEAN DEFAULT FALSE, PRIMARY KEY (from_id, to_id, tmdb_id, type)")):
            cursor.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns});")
        conn.commit()

        conn.close()
    except Exception as e:
        print("[DB ERROR] init_db failed:", e)

def get_user(uid):
    if not uid:
        return None
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("SELECT uid, email, display_name, photo_url, is_public, onboarded, created_at, country, mute_bot FROM users WHERE uid = %s;", (uid,))
        else:
            cursor.execute("SELECT uid, email, display_name, photo_url, is_public, onboarded, created_at, country, mute_bot FROM users WHERE uid = ?;", (uid,))
        row = cursor.fetchone()
        conn.close()
        if not row:
            return None
        if hasattr(row, 'keys'):
            user = dict(row)
            user["is_public"] = bool(user["is_public"])
            user["onboarded"] = bool(user["onboarded"])
            user["mute_bot"] = bool(user["mute_bot"])
            return user
        else:
            return {
                "uid": row[0],
                "email": row[1],
                "display_name": row[2],
                "photo_url": row[3],
                "is_public": bool(row[4]),
                "onboarded": bool(row[5]),
                "created_at": str(row[6]),
                "country": row[7],
                "mute_bot": bool(row[8])
            }
    except Exception as e:
        print("[DB ERROR] get_user failed:", e)
        return None

def create_user(uid, username, password_hash, photo_url, country=None):
    """The new user, or None if the name is taken in any mix of capitals."""
    added = _query("""
        INSERT INTO users (uid, email, display_name, photo_url, country, username_key, password_hash)
        VALUES (?, '', ?, ?, ?, ?, ?) ON CONFLICT (username_key) DO NOTHING;
    """, (uid, username, photo_url, country, username.lower(), password_hash))
    return get_user(uid) if added else None

def ensure_bot(uid, name, photo_url):
    """The bot's account. No password, so nobody can sign in as it. Private, so it can't be found or added."""
    _query("""INSERT INTO users (uid, email, display_name, photo_url, is_public, username_key)
              VALUES (?, '', ?, ?, ?, ?) ON CONFLICT DO NOTHING;""", (uid, name, photo_url, False, name.lower()))

def get_titles_posted_by(user_id):
    return set(_query("SELECT DISTINCT tmdb_id, media_type FROM comments WHERE user_id = ? AND parent_id IS NULL;", (user_id,), fetch=True))

def get_login(username):
    """(uid, password hash) for a username, or (None, None)."""
    rows = _query("SELECT uid, password_hash FROM users WHERE username_key = ?;", (username.lower(),), fetch=True)
    return rows[0] if rows else (None, None)

def set_recovery(uid, recovery_hash):
    _query("UPDATE users SET recovery_hash = ? WHERE uid = ?;", (recovery_hash, uid))

def recover_account(username, old_recovery, password_hash, new_recovery):
    """Swap the password and code, sign out every device, and return the uid. None if the code is wrong."""
    uid = get_login(username)[0]
    # Checked and replaced in one step, so a code can't be used twice
    if not uid or not _query("UPDATE users SET password_hash = ?, recovery_hash = ? WHERE uid = ? AND recovery_hash = ?;",
                             (password_hash, new_recovery, uid, old_recovery)):
        return None
    _query("DELETE FROM sessions WHERE user_id = ?;", (uid,))
    _query("DELETE FROM push_subscriptions WHERE user_id = ?;", (uid,))
    return uid

def get_password_hash(uid):
    rows = _query("SELECT password_hash FROM users WHERE uid = ?;", (uid,), fetch=True)
    return rows[0][0] if rows else None

def add_session(token_hash, user_id, expires_at, now):
    _query("DELETE FROM sessions WHERE expires_at <= ?;", (now,))
    _query("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?);", (token_hash, user_id, expires_at))

def get_session_user(token_hash, now):
    rows = _query("SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?;", (token_hash, now), fetch=True)
    return rows[0][0] if rows else None

def extend_session(token_hash, expires_at):
    _query("UPDATE sessions SET expires_at = ? WHERE token_hash = ?;", (expires_at, token_hash))

def delete_session(token_hash):
    _query("DELETE FROM sessions WHERE token_hash = ?;", (token_hash,))

def update_user_settings(uid, is_public=None, onboarded=None, country=None, photo_url=None, mute_bot=None):
    if not uid:
        return None
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        user = get_user(uid)
        if not user:
            return None
        
        new_public = is_public if is_public is not None else user["is_public"]
        new_onboarded = onboarded if onboarded is not None else user["onboarded"]
        new_country = country if country is not None else user["country"]
        new_photo = photo_url if photo_url is not None else user["photo_url"]

        new_mute = mute_bot if mute_bot is not None else user["mute_bot"]

        if db_url:
            cursor.execute("""
                UPDATE users SET is_public = %s, onboarded = %s, country = %s, photo_url = %s, mute_bot = %s WHERE uid = %s;
            """, (new_public, new_onboarded, new_country, new_photo, bool(new_mute), uid))
        else:
            cursor.execute("""
                UPDATE users SET is_public = ?, onboarded = ?, country = ?, photo_url = ?, mute_bot = ? WHERE uid = ?;
            """, (1 if new_public else 0, 1 if new_onboarded else 0, new_country, new_photo, 1 if new_mute else 0, uid))
        conn.commit()
        conn.close()
        return get_user(uid)
    except Exception as e:
        print("[DB ERROR] update_user_settings failed:", e)
        return None

def load_watchlist(user_id='default_user'):
    try:
        conn = get_connection()
        cursor = conn.cursor()
        db_url = get_db_url()
        if db_url:
            cursor.execute("SELECT tmdb_id, type, title, poster_path, vote_average, release_year, overview, status, added_at FROM watchlist WHERE user_id = %s ORDER BY added_at DESC;", (user_id,))
        else:
            cursor.execute("SELECT tmdb_id, type, title, poster_path, vote_average, release_year, overview, status, added_at FROM watchlist WHERE user_id = ? ORDER BY added_at DESC;", (user_id,))
        rows = cursor.fetchall()
        watchlist = []
        for row in rows:
            if isinstance(row, dict) or hasattr(row, 'keys'):
                r_dict = dict(row)
                v_avg = clean_float(r_dict.get("vote_average"))
                watchlist.append({
                    "tmdb_id": r_dict.get("tmdb_id"),
                    "type": r_dict.get("type", "movie"),
                    "title": r_dict.get("title", ""),
                    "poster_path": r_dict.get("poster_path", ""),
                    "vote_average": v_avg,
                    "release_year": r_dict.get("release_year", ""),
                    "overview": r_dict.get("overview", ""),
                    "status": r_dict.get("status", "plan_to_watch")
                })
            else:
                v_avg = clean_float(row[4])
                watchlist.append({
                    "tmdb_id": row[0],
                    "type": row[1],
                    "title": row[2],
                    "poster_path": row[3],
                    "vote_average": v_avg,
                    "release_year": row[5],
                    "overview": row[6],
                    "status": row[7] if len(row) > 7 else "plan_to_watch"
                })
        conn.close()
        return watchlist
    except Exception as e:
        print("[DB ERROR] load_watchlist failed:", e)
        return []

def add_to_watchlist(item, user_id='default_user'):
    if not isinstance(item, dict):
        return False
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        raw_id = item.get("tmdb_id")
        if raw_id is None:
            raw_id = item.get("id")
        if raw_id is None:
            raw_id = item.get("tmdbId")
        
        if raw_id is None or raw_id == "" or raw_id == "NaN" or str(raw_id).lower() == "none":
            print("[DB ERROR] add_to_watchlist missing valid tmdb_id in item:", item)
            return False

        tmdb_id = int(raw_id)
        v_avg = clean_float(item.get("vote_average"))
        media_type = str(item.get("type") or item.get("media_type") or "movie")
        title = str(item.get("title") or item.get("name") or "Untitled")
        poster_path = str(item.get("poster_path") or "")
        raw_rel = item.get("release_year") or item.get("release_date") or ""
        release_year = str(raw_rel)[:4] if raw_rel else ""
        overview = str(item.get("overview") or "")
        status = str(item.get("status", "plan_to_watch"))

        if db_url:
            cursor.execute("""
                INSERT INTO watchlist (user_id, tmdb_id, type, title, poster_path, vote_average, release_year, overview, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (user_id, tmdb_id) DO UPDATE SET
                    type = EXCLUDED.type,
                    title = EXCLUDED.title,
                    poster_path = EXCLUDED.poster_path,
                    vote_average = EXCLUDED.vote_average,
                    release_year = EXCLUDED.release_year,
                    overview = EXCLUDED.overview,
                    status = EXCLUDED.status;
            """, (user_id, tmdb_id, media_type, title, poster_path, v_avg, release_year, overview, status))
        else:
            cursor.execute("""
                INSERT OR REPLACE INTO watchlist (user_id, tmdb_id, type, title, poster_path, vote_average, release_year, overview, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (user_id, tmdb_id, media_type, title, poster_path, v_avg, release_year, overview, status))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print("[DB ERROR] add_to_watchlist failed:", e)
        return False

def remove_from_watchlist(tmdb_id, user_id='default_user'):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("DELETE FROM watchlist WHERE user_id = %s AND tmdb_id = %s;", (user_id, int(tmdb_id)))
        else:
            cursor.execute("DELETE FROM watchlist WHERE user_id = ? AND tmdb_id = ?;", (user_id, int(tmdb_id)))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print("[DB ERROR] remove_from_watchlist failed:", e)
        return False

def _people(rows):
    return [dict(zip(("uid", "display_name", "photo_url"), r)) for r in rows]

# Blocking works both ways: neither person sees the other. Takes the viewer twice.
def _not_blocked(column):
    return f"""NOT EXISTS (SELECT 1 FROM blocks b WHERE (b.blocker_id = ? AND b.blocked_id = {column})
                                                  OR (b.blocked_id = ? AND b.blocker_id = {column}))"""

def get_public_users(current_uid=None, query=None):
    me = current_uid or ""
    return _people(_query(f"""
        SELECT uid, display_name, photo_url FROM users
        WHERE is_public = ? AND uid <> ? AND LOWER(display_name) LIKE ? AND {_not_blocked("uid")}
        ORDER BY display_name ASC LIMIT 50;""", (True, me, f"%{(query or '').lower()}%", me, me), fetch=True))

def _connected(user_id, where, params):
    return _people(_query(f"""
        SELECT DISTINCT u.uid, u.display_name, u.photo_url FROM connections c
        JOIN users u ON u.uid = CASE WHEN c.requester_id = ? THEN c.receiver_id ELSE c.requester_id END
        WHERE {where} ORDER BY u.display_name;""", (user_id, *params), fetch=True))

def get_user_connections(user_id):
    return _connected(user_id, "c.status = 'accepted' AND (c.requester_id = ? OR c.receiver_id = ?)", (user_id, user_id))

def get_requests(user_id):
    """People waiting for this person's answer, and the ones they are waiting on."""
    return {"incoming": _connected(user_id, "c.status <> 'accepted' AND c.receiver_id = ?", (user_id,)),
            "sent": [p["uid"] for p in _connected(user_id, "c.status <> 'accepted' AND c.requester_id = ?", (user_id,))]}

def connection_state(me, other):
    """'friends', 'sent', 'received' or None."""
    rows = _query("""SELECT status, requester_id FROM connections
                     WHERE (requester_id = ? AND receiver_id = ?) OR (requester_id = ? AND receiver_id = ?);""", (me, other, other, me), fetch=True)
    if any(status == "accepted" for status, _ in rows):
        return "friends"
    return ("sent" if rows[0][1] == me else "received") if rows else None

def are_connected(a, b):
    return connection_state(a, b) == "friends"

def is_blocked(a, b):
    """Whether either has blocked the other."""
    return bool(_query("SELECT 1 FROM blocks WHERE (blocker_id = ? AND blocked_id = ?) OR (blocker_id = ? AND blocked_id = ?);",
                       (a, b, b, a), fetch=True))

def has_blocked(me, other):
    return bool(_query("SELECT 1 FROM blocks WHERE blocker_id = ? AND blocked_id = ?;", (me, other), fetch=True))

def get_blocked(me):
    return _people(_query("""SELECT u.uid, u.display_name, u.photo_url FROM blocks b JOIN users u ON u.uid = b.blocked_id
                             WHERE b.blocker_id = ? ORDER BY u.display_name;""", (me,), fetch=True))

def set_block(me, other, on):
    if not on:
        _query("DELETE FROM blocks WHERE blocker_id = ? AND blocked_id = ?;", (me, other))
        return
    _query("INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?) ON CONFLICT DO NOTHING;", (me, other))
    manage_connection(me, other, "remove")
    for a, b in ((me, other), (other, me)):
        _query("DELETE FROM notifications WHERE user_id = ? AND from_id = ?;", (a, b))

def can_view_watchlist(viewer, owner):
    if viewer == owner:
        return True
    user = get_user(owner)
    return bool(user) and not is_blocked(viewer, owner) and (user["is_public"] or are_connected(viewer, owner))

def manage_connection(me, other, action="request"):
    """request, accept or remove. False if it isn't allowed."""
    if action == "remove":
        _query("DELETE FROM connections WHERE (requester_id = ? AND receiver_id = ?) OR (requester_id = ? AND receiver_id = ?);",
               (me, other, other, me))
        _query("DELETE FROM plans WHERE (from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ?);", (me, other, other, me))
        return True
    accepted = _query("UPDATE connections SET status = 'accepted' WHERE requester_id = ? AND receiver_id = ?;", (other, me))
    if accepted or action == "accept":
        return bool(accepted)
    receiver = get_user(other)
    if me == other or not receiver or is_blocked(me, other):
        return False
    if connection_state(me, other):
        return True
    if not receiver["is_public"]:
        return False
    _query("INSERT INTO connections (requester_id, receiver_id, status) VALUES (?, ?, 'pending') ON CONFLICT DO NOTHING;", (me, other))
    return True

def befriend(a, b):
    """Friends straight away, for someone who used the other's own invite link."""
    manage_connection(a, b, "remove")
    _query("INSERT INTO connections (requester_id, receiver_id, status) VALUES (?, ?, 'accepted') ON CONFLICT DO NOTHING;", (a, b))

def get_invite_code(uid, make):
    find = lambda: _query("SELECT invite_code FROM users WHERE uid = ?;", (uid,), fetch=True)[0][0]
    if not find():
        _query("UPDATE users SET invite_code = ? WHERE uid = ? AND invite_code IS NULL;", (make(), uid))
    return find()

def get_inviter(code):
    rows = _query("SELECT uid, display_name, photo_url FROM users WHERE invite_code = ?;", (code,), fetch=True) if code else []
    return _people(rows)[0] if rows else None

def add_report(reporter, about, reported, reason, words):
    """False if they had already reported it."""
    return _query("INSERT INTO reports (reporter_id, about, reported_id, reason, words) VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING;",
                  (reporter, about, reported, reason, words)) == 1

def get_open_reports():
    """Newest first, one entry for each post or person however many reported it."""
    rows = _query("""SELECT r.about, r.reason, r.words, u.uid, u.display_name, u.photo_url FROM reports r JOIN users u ON u.uid = r.reported_id
                     WHERE COALESCE(r.handled, FALSE) = ? ORDER BY r.created_at DESC;""", (False,), fetch=True)
    found = {}
    for about, reason, words, *person in rows:
        entry = found.setdefault(about, {"about": about, "words": words, "user": _people([person])[0], "reasons": [], "count": 0})
        entry["count"] += 1
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)
    return list(found.values())

def close_report(about):
    _query("UPDATE reports SET handled = ? WHERE about = ?;", (True, about))

def count_people(bot_uid):
    """Everyone, those who joined in the last seven days, and what people have posted."""
    week = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    return dict(zip(("people", "week", "posts"), _query("""
        SELECT (SELECT COUNT(*) FROM users WHERE uid <> ?), (SELECT COUNT(*) FROM users WHERE uid <> ? AND created_at >= ?),
               (SELECT COUNT(*) FROM comments WHERE user_id <> ? AND parent_id IS NULL) + (SELECT COUNT(*) FROM ratings WHERE user_id <> ?);""",
        (bot_uid, bot_uid, week, bot_uid, bot_uid), fetch=True)[0]))

def list_people(bot_uid, query=""):
    """Newest first."""
    rows = _query("""
        SELECT u.uid, u.display_name, u.photo_url, u.created_at,
               (SELECT COUNT(*) FROM comments c WHERE c.user_id = u.uid AND c.parent_id IS NULL) + (SELECT COUNT(*) FROM ratings r WHERE r.user_id = u.uid)
        FROM users u WHERE u.uid <> ? AND LOWER(u.display_name) LIKE ? ORDER BY u.created_at DESC, u.uid LIMIT 200;""",
        (bot_uid, f"%{query.lower()}%"), fetch=True)
    return [{**_people([r[:3]])[0], "joined": str(r[3])[:10], "posts": r[4]} for r in rows]

# Every column that says whose row it is
OWNED = (("watchlist", "user_id"), ("ratings", "user_id"), ("comments", "user_id"), ("custom_reminders", "user_id"), ("sent_alerts", "user_id"),
         ("push_subscriptions", "user_id"), ("notifications", "user_id"), ("notifications", "from_id"), ("sessions", "user_id"), ("likes", "user_id"),
         ("connections", "requester_id"), ("connections", "receiver_id"), ("blocks", "blocker_id"), ("blocks", "blocked_id"),
         ("reports", "reporter_id"), ("reports", "reported_id"), ("watched", "user_id"), ("episodes", "user_id"), ("plans", "from_id"), ("plans", "to_id"))

def delete_accounts(cursor, who, params=()):
    """Everything belonging to the users that `who` selects, other people's replies to
    their posts, and any likes left without a post. The caller commits."""
    run = lambda sql: cursor.execute(_sql(sql.format(who=who)), tuple(params) * sql.count("{who}"))
    run("DELETE FROM comments WHERE parent_id IN (SELECT id FROM comments WHERE user_id IN ({who}))")
    for table, column in OWNED:
        run(f"DELETE FROM {table} WHERE {column} IN ({{who}})")
    run("DELETE FROM likes WHERE kind = 'commented' AND post_id NOT IN (SELECT id FROM comments)")
    run("DELETE FROM likes WHERE kind = 'rated' AND post_id NOT IN (SELECT id FROM ratings)")
    run("DELETE FROM users WHERE uid IN ({who})")

def delete_account(uid):
    conn = get_connection()
    try:
        delete_accounts(conn.cursor(), "SELECT uid FROM users WHERE uid = ?", (uid,))
        conn.commit()  # all of it or none of it
    finally:
        conn.close()

def add_rating(user_id, tmdb_id, score, review="", media_type=None, spoiler=False):
    try:
        _query("""
            INSERT INTO ratings (user_id, tmdb_id, score, review, media_type, spoiler) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id, tmdb_id) DO UPDATE SET score = excluded.score, review = excluded.review, spoiler = excluded.spoiler,
                media_type = COALESCE(excluded.media_type, ratings.media_type), updated_at = CURRENT_TIMESTAMP;
        """, (user_id, int(tmdb_id), float(score), review, media_type, spoiler))
        return True
    except Exception as e:
        print("[DB ERROR] add_rating failed:", type(e).__name__)
        return False

def get_ratings(tmdb_id=None, user_id=None, viewer=None):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        sql = "SELECT r.id, r.user_id, r.tmdb_id, r.score, r.review, r.updated_at, u.display_name, u.photo_url, r.media_type FROM ratings r LEFT JOIN users u ON r.user_id = u.uid"
        params = []
        where = []
        if tmdb_id:
            where.append("r.tmdb_id = %s" if db_url else "r.tmdb_id = ?")
            params.append(int(tmdb_id))
        if user_id:
            where.append("r.user_id = %s" if db_url else "r.user_id = ?")
            params.append(user_id)
        if viewer:
            where.append(_sql(_not_blocked("r.user_id")))
            params += [viewer, viewer]
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY r.updated_at DESC LIMIT 50;"
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
        ratings = []
        for r in rows:
            if isinstance(r, dict) or hasattr(r, 'keys'):
                ratings.append({
                    "id": r["id"], "user_id": r["user_id"], "tmdb_id": r["tmdb_id"],
                    "score": clean_float(r["score"]), "review": r["review"],
                    "updated_at": str(r["updated_at"]), "user_name": r["display_name"] or "User",
                    "user_photo": r["photo_url"], "type": r["media_type"]
                })
            else:
                ratings.append({
                    "id": r[0], "user_id": r[1], "tmdb_id": r[2],
                    "score": clean_float(r[3]), "review": r[4],
                    "updated_at": str(r[5]), "user_name": r[6] or "User",
                    "user_photo": r[7], "type": r[8]
                })
        conn.close()
        return ratings
    except Exception as e:
        print("[DB ERROR] get_ratings failed:", e)
        return []

def delete_rating(rating_id, user_id):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        sql = "DELETE FROM ratings WHERE id = %s AND user_id = %s;" if db_url else "DELETE FROM ratings WHERE id = ? AND user_id = ?;"
        cursor.execute(sql, (int(rating_id), str(user_id)))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print("[DB ERROR] delete_rating failed:", e)
        return False

def delete_comment(comment_id, user_id):
    """Theirs only, with the replies to it."""
    if not _query("DELETE FROM comments WHERE id = ? AND user_id = ?;", (int(comment_id), str(user_id))):
        return False
    _query("DELETE FROM comments WHERE parent_id = ?;", (int(comment_id),))
    return True

def add_comment(user_id, tmdb_id, content, target_user_id=None, parent_id=None, media_type=None, spoiler=False):
    parent = int(parent_id) if str(parent_id).isdigit() else None
    try:
        _query("INSERT INTO comments (user_id, tmdb_id, target_user_id, parent_id, content, media_type, spoiler) VALUES (?, ?, ?, ?, ?, ?, ?);",
               (user_id, int(tmdb_id), target_user_id, parent, content, media_type, spoiler))
        return True
    except Exception as e:
        print("[DB ERROR] add_comment failed:", type(e).__name__)
        return False

def get_comment(comment_id):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        sql = "SELECT c.id, c.user_id, c.tmdb_id, c.content, u.display_name FROM comments c LEFT JOIN users u ON c.user_id = u.uid WHERE c.id = %s" if db_url else "SELECT c.id, c.user_id, c.tmdb_id, c.content, u.display_name FROM comments c LEFT JOIN users u ON c.user_id = u.uid WHERE c.id = ?"
        cursor.execute(sql, (int(comment_id),))
        r = cursor.fetchone()
        conn.close()
        if not r:
            return None
        if isinstance(r, dict) or hasattr(r, 'keys'):
            return dict(r)
        return {
            "id": r[0], "user_id": r[1], "tmdb_id": r[2], "content": r[3], "display_name": r[4]
        }
    except Exception as e:
        print("[DB ERROR] get_comment failed:", e)
        return None

def get_comments(tmdb_id=None, target_user_id=None, user_id=None, viewer=None):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        sql = "SELECT c.id, c.user_id, c.tmdb_id, c.target_user_id, c.parent_id, c.content, c.created_at, u.display_name, u.photo_url, c.media_type FROM comments c LEFT JOIN users u ON c.user_id = u.uid"
        params = []
        where = []
        if tmdb_id:
            where.append("c.tmdb_id = %s" if db_url else "c.tmdb_id = ?")
            params.append(int(tmdb_id))
        if target_user_id:
            where.append("c.target_user_id = %s" if db_url else "c.target_user_id = ?")
            params.append(target_user_id)
        if user_id:
            where.append("c.user_id = %s" if db_url else "c.user_id = ?")
            params.append(user_id)
        if viewer:
            where.append(_sql(_not_blocked("c.user_id")))
            params += [viewer, viewer]
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.created_at DESC LIMIT 200;"
        cursor.execute(sql, tuple(params))
        rows = cursor.fetchall()
        comments = []
        for r in rows:
            if isinstance(r, dict) or hasattr(r, 'keys'):
                comments.append({
                    "id": r["id"], "user_id": r["user_id"], "tmdb_id": r["tmdb_id"],
                    "target_user_id": r["target_user_id"], "parent_id": r["parent_id"],
                    "content": r["content"],
                    "created_at": utc_for_api(r["created_at"]), "user_name": r["display_name"] or "User",
                    "user_photo": r["photo_url"], "type": r["media_type"]
                })
            else:
                comments.append({
                    "id": r[0], "user_id": r[1], "tmdb_id": r[2],
                    "target_user_id": r[3], "parent_id": r[4], "content": r[5],
                    "created_at": utc_for_api(r[6]), "user_name": r[7] or "User",
                    "user_photo": r[8], "type": r[9]
                })
        conn.close()
        return comments
    except Exception as e:
        print("[DB ERROR] get_comments failed:", e)
        return []

def get_user_activity(user_id):
    ratings = get_ratings(user_id=user_id)
    comments = get_comments(user_id=user_id)
    
    # Lookup title/poster from watchlist if available
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT tmdb_id, title, poster_path, type FROM watchlist;")
        w_rows = cursor.fetchall()
        conn.close()
        w_map = {}
        for row in w_rows:
            if isinstance(row, dict) or hasattr(row, 'keys'):
                if row["tmdb_id"] is not None:
                    w_map[int(row["tmdb_id"])] = {
                        "title": row["title"],
                        "poster_path": row["poster_path"],
                        "type": row["type"]
                    }
            else:
                if row[0] is not None:
                    w_map[int(row[0])] = {
                        "title": row[1],
                        "poster_path": row[2],
                        "type": row[3]
                    }
    except Exception as e:
        print("[DB ERROR] get_user_activity lookup failed:", e)
        w_map = {}
        
    for r in ratings:
        t_id = int(r["tmdb_id"])
        if t_id in w_map and r["type"] in (None, w_map[t_id]["type"]):
            r["title"] = w_map[t_id]["title"]
            r["poster_path"] = w_map[t_id]["poster_path"]
            r["type"] = w_map[t_id]["type"]
            
    for c in comments:
        t_id = int(c["tmdb_id"])
        if t_id in w_map and c["type"] in (None, w_map[t_id]["type"]):
            c["title"] = w_map[t_id]["title"]
            c["poster_path"] = w_map[t_id]["poster_path"]
            c["type"] = w_map[t_id]["type"]
            
    return {"ratings": ratings, "comments": comments}

def claim_alert(user_id, alert_key):
    """True for exactly one caller, who should then send the alert."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(_sql(
            "INSERT INTO sent_alerts (user_id, alert_key) VALUES (?, ?) ON CONFLICT (user_id, alert_key) DO NOTHING;"
        ), (user_id, alert_key))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()

def release_alert(user_id, alert_key):
    """Give up a claim after a failed send, so the next check retries."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(_sql("DELETE FROM sent_alerts WHERE user_id = ? AND alert_key = ?;"), (user_id, alert_key))
        conn.commit()
    finally:
        conn.close()

def add_custom_reminder(user_id, tmdb_id, media_title, media_type='movie', poster_path='', remind_at='', note=''):
    remind_at = to_utc(remind_at)
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("""
                INSERT INTO custom_reminders (user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id;
            """, (user_id, int(tmdb_id), str(media_title), str(media_type or 'movie'), str(poster_path or ''), str(remind_at), str(note or '')))
            new_id = cursor.fetchone()[0]
        else:
            cursor.execute("""
                INSERT INTO custom_reminders (user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note)
                VALUES (?, ?, ?, ?, ?, ?, ?);
            """, (user_id, int(tmdb_id), str(media_title), str(media_type or 'movie'), str(poster_path or ''), str(remind_at), str(note or '')))
            new_id = cursor.lastrowid
        conn.commit()
        conn.close()
        return {
            "id": new_id,
            "user_id": user_id,
            "tmdb_id": tmdb_id,
            "media_title": media_title,
            "media_type": media_type,
            "poster_path": poster_path,
            "remind_at": utc_for_api(remind_at),
            "note": note,
            "is_sent": False
        }
    except Exception as e:
        print("[DB ERROR] add_custom_reminder failed:", e)
        return None

def get_user_reminders(user_id):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("""
                SELECT id, user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note, is_sent, created_at
                FROM custom_reminders
                WHERE user_id = %s AND is_sent = FALSE
                ORDER BY remind_at ASC;
            """, (user_id,))
        else:
            cursor.execute("""
                SELECT id, user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note, is_sent, created_at
                FROM custom_reminders
                WHERE user_id = ? AND is_sent = 0
                ORDER BY remind_at ASC;
            """, (user_id,))
        rows = cursor.fetchall()
        reminders = []
        for r in rows:
            if isinstance(r, dict) or hasattr(r, 'keys'):
                reminders.append({
                    "id": r["id"], "user_id": r["user_id"], "tmdb_id": r["tmdb_id"],
                    "media_title": r["media_title"], "media_type": r["media_type"],
                    "poster_path": r["poster_path"], "remind_at": utc_for_api(r["remind_at"]),
                    "note": r["note"], "is_sent": bool(r["is_sent"]), "created_at": str(r["created_at"])
                })
            else:
                reminders.append({
                    "id": r[0], "user_id": r[1], "tmdb_id": r[2],
                    "media_title": r[3], "media_type": r[4],
                    "poster_path": r[5], "remind_at": utc_for_api(r[6]),
                    "note": r[7], "is_sent": bool(r[8]), "created_at": str(r[9])
                })
        conn.close()
        return reminders
    except Exception as e:
        print("[DB ERROR] get_user_reminders failed:", e)
        return []

def update_custom_reminder(reminder_id, user_id, remind_at, note=''):
    remind_at = to_utc(remind_at)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(_sql(
            "UPDATE custom_reminders SET remind_at = ?, note = ? WHERE id = ? AND user_id = ? AND NOT is_sent;"
        ), (remind_at, str(note or ''), int(reminder_id), user_id))
        conn.commit()
        return cursor.rowcount == 1
    finally:
        conn.close()

def get_due_reminders():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("""
                SELECT id, user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note
                FROM custom_reminders
                WHERE is_sent = FALSE AND remind_at <= %s;
            """, (now,))
        else:
            cursor.execute("""
                SELECT id, user_id, tmdb_id, media_title, media_type, poster_path, remind_at, note
                FROM custom_reminders
                WHERE is_sent = 0 AND REPLACE(remind_at, 'T', ' ') <= ?;
            """, (now,))
        rows = cursor.fetchall()
        due = []
        for r in rows:
            if isinstance(r, dict) or hasattr(r, 'keys'):
                due.append({
                    "id": r["id"], "user_id": r["user_id"], "tmdb_id": r["tmdb_id"],
                    "media_title": r["media_title"], "media_type": r["media_type"],
                    "poster_path": r["poster_path"], "remind_at": str(r["remind_at"]),
                    "note": r["note"]
                })
            else:
                due.append({
                    "id": r[0], "user_id": r[1], "tmdb_id": r[2],
                    "media_title": r[3], "media_type": r[4],
                    "poster_path": r[5], "remind_at": str(r[6]),
                    "note": r[7]
                })
        conn.close()
        return due
    except Exception as e:
        print("[DB ERROR] get_due_reminders failed:", e)
        return []

def mark_reminder_sent(reminder_id):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("UPDATE custom_reminders SET is_sent = TRUE WHERE id = %s;", (reminder_id,))
        else:
            cursor.execute("UPDATE custom_reminders SET is_sent = 1 WHERE id = ?;", (reminder_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print("[DB ERROR] mark_reminder_sent failed:", e)
        return False

def delete_custom_reminder(reminder_id, user_id):
    db_url = get_db_url()
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if db_url:
            cursor.execute("DELETE FROM custom_reminders WHERE id = %s AND user_id = %s;", (reminder_id, user_id))
        else:
            cursor.execute("DELETE FROM custom_reminders WHERE id = ? AND user_id = ?;", (reminder_id, user_id))
        conn.commit()
        conn.close()
        return True
    except Exception as e:
        print("[DB ERROR] delete_custom_reminder failed:", e)
        return False

def _query(sql, params=(), fetch=False):
    """Run one statement written with ? placeholders."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(_sql(sql), params)
        rows = [tuple(r) for r in cursor.fetchall()] if fetch else cursor.rowcount
        conn.commit()
        return rows
    finally:
        conn.close()

def get_or_create_setting(name, make):
    """A value made once and shared by every process that asks for it."""
    find = lambda: _query("SELECT value FROM app_settings WHERE name = ?;", (name,), fetch=True)
    rows = find()
    if not rows:
        _query("INSERT INTO app_settings (name, value) VALUES (?, ?) ON CONFLICT (name) DO NOTHING;", (name, make()))
        rows = find()
    return rows[0][0]

def get_user_ids():
    return [r[0] for r in _query("SELECT uid FROM users;", fetch=True)]

def save_subscription(user_id, endpoint, p256dh, auth):
    """A device belongs to whoever turned notifications on there last."""
    _query("""
        INSERT INTO push_subscriptions (endpoint, user_id, p256dh, auth) VALUES (?, ?, ?, ?)
        ON CONFLICT (endpoint) DO UPDATE SET user_id = excluded.user_id, p256dh = excluded.p256dh, auth = excluded.auth;
    """, (endpoint, user_id, p256dh, auth))

def delete_subscription(endpoint, user_id):
    _query("DELETE FROM push_subscriptions WHERE endpoint = ? AND user_id = ?;", (endpoint, user_id))

def get_subscriptions(user_id):
    rows = _query("SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE user_id = ? ORDER BY created_at DESC LIMIT 10;",
                  (user_id,), fetch=True)
    return [dict(zip(("endpoint", "p256dh", "auth"), r)) for r in rows]

def add_notification(user_id, title, body, url="/", alert_key=None, from_id=None):
    _query("""
        INSERT INTO notifications (user_id, alert_key, title, body, url, from_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (user_id, alert_key) DO NOTHING;
    """, (user_id, alert_key, title, body, url, from_id, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))

def get_notifications(user_id):
    rows = _query("SELECT id, title, body, url, is_read, created_at FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 50;",
                  (user_id,), fetch=True)
    unread = _query("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0;", (user_id,), fetch=True)[0][0]
    return {"unread": unread, "items": [
        {"id": r[0], "title": r[1], "body": r[2], "url": r[3], "is_read": bool(r[4]), "created_at": utc_for_api(r[5])}
        for r in rows]}

def mark_notifications_read(user_id, up_to):
    _query("UPDATE notifications SET is_read = 1 WHERE user_id = ? AND id <= ?;", (user_id, up_to))

POST_TABLES = {"rated": "ratings", "commented": "comments"}

def get_post(kind, post_id):
    words = "review" if kind == "rated" else "content"
    rows = _query(f"SELECT user_id, tmdb_id, media_type, {words} FROM {POST_TABLES[kind]} WHERE id = ?;", (post_id,), fetch=True)
    return dict(zip(("user_id", "tmdb_id", "type", "text"), rows[0])) if rows else None

def set_like(user_id, kind, post_id, on):
    if on:
        _query("INSERT INTO likes (user_id, kind, post_id) VALUES (?, ?, ?) ON CONFLICT (kind, post_id, user_id) DO NOTHING;",
               (user_id, kind, post_id))
    else:
        _query("DELETE FROM likes WHERE user_id = ? AND kind = ? AND post_id = ?;", (user_id, kind, post_id))

def get_events(viewer, title=None, limit=80, also=None, by=None, liked_by=None):
    """Posts newest first. With no title: what the viewer and their friends posted
    and what friends saved or watched, plus one more account if given. With (tmdb_id, type): everyone's posts about that title.
    by and liked_by give one person's posts, or the posts they liked."""
    posts = "e.kind IN ('rated', 'commented')"
    if by:
        where, params = f"{posts} AND e.user_id = ?", (by,)
    elif liked_by:
        where, params = "EXISTS (SELECT 1 FROM likes l WHERE l.kind = e.kind AND l.post_id = e.id AND l.user_id = ?)", (liked_by,)
    elif title:
        where, params = f"{posts} AND e.tmdb_id = ? AND (e.type = ? OR e.type IS NULL)", tuple(title)
    else:
        where = f"""(({posts} AND e.user_id IN (?, ?)) OR e.user_id IN (
            SELECT CASE WHEN requester_id = ? THEN receiver_id ELSE requester_id END
            FROM connections WHERE status = 'accepted' AND (requester_id = ? OR receiver_id = ?)))"""
        params = (viewer, also or viewer, viewer, viewer, viewer)
    saved_type = "(SELECT MIN(w.type) FROM watchlist w WHERE w.tmdb_id = p.tmdb_id)"
    rows = _query(f"""
        WITH events AS (
            SELECT 'saved' AS kind, 0 AS id, user_id, tmdb_id, type, title, poster_path,
                   CAST(NULL AS NUMERIC) AS score, CAST(NULL AS TEXT) AS note, added_at AS happened_at, FALSE AS spoiler FROM watchlist
            UNION ALL
            SELECT 'watched', 0, w.user_id, w.tmdb_id, w.type, w.title, w.poster_path, CAST(NULL AS NUMERIC), CAST(NULL AS TEXT), w.watched_at, FALSE
            FROM watched w WHERE NOT EXISTS (SELECT 1 FROM ratings r WHERE r.user_id = w.user_id AND r.tmdb_id = w.tmdb_id
                                             AND (r.media_type = w.type OR r.media_type IS NULL))
            UNION ALL
            SELECT 'rated', p.id, p.user_id, p.tmdb_id, COALESCE(p.media_type, {saved_type}), CAST(NULL AS TEXT), CAST(NULL AS TEXT),
                   p.score, p.review, p.updated_at, COALESCE(p.spoiler, FALSE) FROM ratings p
            UNION ALL
            SELECT 'commented', p.id, p.user_id, p.tmdb_id, COALESCE(p.media_type, {saved_type}), CAST(NULL AS TEXT), CAST(NULL AS TEXT),
                   CAST(NULL AS NUMERIC), p.content, p.created_at, COALESCE(p.spoiler, FALSE) FROM comments p WHERE p.parent_id IS NULL
        )
        SELECT e.kind, e.id, u.uid, u.display_name, u.photo_url, e.tmdb_id, e.type, e.title, e.poster_path, e.score, e.note, e.happened_at,
               (SELECT COUNT(*) FROM likes l WHERE l.kind = e.kind AND l.post_id = e.id),
               (SELECT COUNT(*) FROM likes l WHERE l.kind = e.kind AND l.post_id = e.id AND l.user_id = ?),
               (SELECT COUNT(*) FROM comments r WHERE e.kind = 'commented' AND r.parent_id = e.id AND {_not_blocked("r.user_id")}), e.spoiler
        FROM events e JOIN users u ON u.uid = e.user_id
        WHERE e.happened_at IS NOT NULL AND {_not_blocked("e.user_id")} AND {where}
        ORDER BY e.happened_at DESC, e.id DESC LIMIT ?;
    """, (*[viewer] * 5, *params, limit), fetch=True)
    keys = ("kind", "id", "uid", "display_name", "photo_url", "tmdb_id", "type", "title", "poster_path", "score", "text", "at",
            "likes", "liked", "replies", "spoiler")
    events = [dict(zip(keys, r)) for r in rows]
    for e in events:
        e["score"] = clean_float(e["score"])
        e["at"] = utc_for_api(e["at"])
        e["liked"], e["spoiler"] = bool(e["liked"]), bool(e["spoiler"])
    return events
