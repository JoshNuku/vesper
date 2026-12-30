"""Removes accounts made with Google sign-in, which nobody can sign in to any more.

    python python/remove_google_accounts.py            lists them, changes nothing
    python python/remove_google_accounts.py --delete   deletes them for good

Uses the database in .env.local (a DATABASE_URL= line), then the DATABASE_URL
setting, then the local file. The app never reads .env.local.
"""
import os
import sys

from db import _sql, get_connection, get_db_url

# Every table whose user_id column says whose row it is. Likes and comments need more care below.
OWNED = ("watchlist", "ratings", "comments", "custom_reminders", "sent_alerts", "push_subscriptions", "notifications", "sessions")
GOOGLE = "SELECT uid FROM users WHERE username_key IS NULL"


def delete_all(cursor):
    """Theirs, other people's replies to their posts, and any likes left without a post."""
    run = lambda sql: cursor.execute(_sql(sql))
    run(f"DELETE FROM comments WHERE parent_id IN (SELECT id FROM comments WHERE user_id IN ({GOOGLE}))")
    for table in OWNED:
        run(f"DELETE FROM {table} WHERE user_id IN ({GOOGLE})")
    run(f"DELETE FROM likes WHERE user_id IN ({GOOGLE})")
    run("DELETE FROM likes WHERE kind = 'commented' AND post_id NOT IN (SELECT id FROM comments)")
    run("DELETE FROM likes WHERE kind = 'rated' AND post_id NOT IN (SELECT id FROM ratings)")
    run(f"DELETE FROM connections WHERE requester_id IN ({GOOGLE}) OR receiver_id IN ({GOOGLE})")
    run("DELETE FROM users WHERE username_key IS NULL")


def use_env_local():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env.local")
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                name, _, value = line.strip().partition("=")
                if name.strip() == "DATABASE_URL" and value.strip():
                    os.environ["DATABASE_URL"] = value.strip().strip("\"'")


def main(args):
    conn = get_connection()
    try:
        cursor = conn.cursor()
        print("Database:", "Postgres (DATABASE_URL)" if get_db_url() else "the local file on this computer")
        try:
            cursor.execute("SELECT display_name, created_at FROM users WHERE username_key IS NULL ORDER BY created_at;")
        except Exception as e:
            sys.exit(f"Couldn't read the accounts. Start the new version of Vesper on this database once, then try again. ({type(e).__name__})")
        people = [tuple(row) for row in cursor.fetchall()]
        if not people:
            print("No Google accounts here.")
            return
        print(f"{len(people)} Google account{'' if len(people) == 1 else 's'}:")
        for name, created in people:
            print(f"  {name or 'No name'}, joined {str(created)[:10]}")
        if "--delete" not in args:
            print("Nothing was deleted. Add --delete to remove them and everything they saved or posted. It can't be undone.")
            return
        delete_all(cursor)
        conn.commit()  # all of it or none of it
        print("Deleted.")
    finally:
        conn.close()


if __name__ == "__main__":
    use_env_local()
    main(sys.argv[1:])
